#!/usr/bin/env python3
"""Read-only SerpApi flight search; publish only validated, selected round trips."""
import os, json, re, hashlib, datetime as dt, urllib.request, urllib.parse, pathlib, sys
KEY=os.environ.get("SERPAPI_KEY","")
FILE=pathlib.Path("public/index.html")
AIRPORTS={"FLN":"Florianópolis","NVT":"Navegantes","JOI":"Joinville","CWB":"Curitiba","POA":"Porto Alegre","GRU":"Guarulhos","VCP":"Campinas","LIS":"Lisboa","OPO":"Porto","FAO":"Faro"}
WINDOW_START="2027-07-18"
WINDOW_END="2027-08-05"
TODAY=dt.datetime.now(dt.timezone.utc).date()
STAMP=TODAY.isoformat()
LIMIT=10
used=0
budget=0
def request(path, params):
    # Never print a URL containing the key or a raw API response.
    try:
        url="https://serpapi.com/"+path+"?"+urllib.parse.urlencode({**params,"api_key":KEY})
        with urllib.request.urlopen(url,timeout=85) as r:
            return json.load(r)
    except Exception as e:
        raise RuntimeError("SerpApi: "+type(e).__name__+" (credenciais e URL omitidas)") from None
def api(params):
    global used
    if used>=budget: raise RuntimeError("Limite de consultas desta execução atingido")
    used+=1
    r=request("search.json",{"engine":"google_flights","currency":"BRL","hl":"en","gl":"br","type":1,"travel_class":1,"adults":2,"children":1,**params})
    if r.get("error"):
        if "no results" in str(r["error"]).lower() or "haven't returned" in str(r["error"]).lower(): return {}
        msg=str(r["error"]).replace(KEY,"[redacted]")
        msg=re.sub(r'https?://\S+','[URL omitida]',msg)
        msg=re.sub(r'(?i)(api[_ -]?key\s*[=:]\s*)\S+',r'\1[redacted]',msg)
        raise RuntimeError("SerpApi: "+msg[:350])
    if r.get("search_metadata",{}).get("status") not in (None,"Success"):
        raise RuntimeError("Pesquisa não concluída")
    return r
def priced(r):
    return sorted([o for k in ("best_flights","other_flights") for o in r.get(k,[]) if isinstance(o.get("price"),(int,float)) and o["price"]>0 and o.get("flights")],key=lambda o:o["price"])
def airport(f,which):
    return f.get(which+"_airport",{}).get("id","")
def date(f,which):
    return str(f.get(which+"_airport",{}).get("time",""))[:10]
def valid_pair(out,back):
    f,b=out["flights"],back["flights"]
    return (airport(f[0],"departure") in AIRPORTS and airport(f[-1],"arrival") in ("LIS","OPO","FAO")
        and airport(b[0],"departure")==airport(f[-1],"arrival") and airport(b[-1],"arrival")==airport(f[0],"departure")
        and WINDOW_START<=date(f[0],"departure")<=WINDOW_END and WINDOW_START<=date(b[-1],"arrival")<=WINDOW_END
        and date(f[-1],"arrival") and date(b[0],"departure") and 12<=(dt.date.fromisoformat(date(b[0],"departure"))-dt.date.fromisoformat(date(f[-1],"arrival"))).days<=16)
def money(x): return "R$ "+format(x,",.2f").replace(",","X").replace(".",",").replace("X",".")
def describe_flights(f):
    return " / ".join(str(x.get("flight_number","Nº não informado"))+" "+airport(x,"departure")+"→"+airport(x,"arrival")+" ("+str(x.get("departure_airport",{}).get("time",""))+" – "+str(x.get("arrival_airport",{}).get("time",""))+")" for x in f)
def policy(lines):
    lines=[x for x in lines if isinstance(x,str)]
    raw="; ".join(lines)
    low=raw.lower()
    personal="A confirmar"
    cabin="A confirmar"
    checked="A confirmar"
    fee=None
    fee_text=""
    if re.search(r"free personal item|personal item.*free|personal item included",low): personal="Incluído; dimensões a confirmar"
    if re.search(r"no (free )?carry[- ]on|carry[- ]on.*(fee|not included)",low): cabin="Não incluída ou sujeita a cobrança; verificar tarifa"
    elif re.search(r"free carry[- ]on|carry[- ]on.*free|carry[- ]on included",low): cabin="Incluída; peso a confirmar"
    if re.search(r"(?:no checked bags|checked baggage for a fee|checked bag.*not included)",low): checked="Não incluída ou indisponível nesta tarifa; verificar"
    if re.search(r"(?:checked bag[^;]*free|free checked bag)",low):
        checked="Incluída; "+("até 23 kg" if "23 kg" in low else "peso e quantidade a confirmar")
    for line in lines:
        if re.search(r"(?:1st|first) checked bag\s*:",line,re.I):
            fee_text=line.split(":",1)[1].strip()
            # Provider labels may omit weight and scope; never assume 23 kg or per direction.
            checked="Primeira mala cobrada; peso a confirmar"
            break
    return personal,cabin,checked,fee_text,raw
def make_offer(out,back,option,booking,params):
    fs,bs=out["flights"],back["flights"]
    o,t=airport(fs[0],"departure"),airport(fs[-1],"arrival")
    od,rd=date(fs[0],"departure"),date(bs[0],"departure")
    total=option["price"]
    title=option.get("option_title") or "Tarifa sem nome informado"
    seller=option.get("book_with") or "Vendedor não informado"
    # Use only the selected booking option's baggage; no mixing fares.
    pp,cb,ch,ft,raw=policy(option.get("baggage_prices",[]))
    parts=booking.get("baggage_prices",{})
    note="Condições da opção de reserva selecionada; confirmar no vendedor. "
    if raw: note+="Retorno da fonte (em inglês): "+raw+". "
    if ft: note+="Primeira mala: "+ft+" (moeda solicitada BRL; peso e incidência por sentido não especificados pela fonte). "
    # Only use directional policies as additional context if they are clearly separated,
    # never as a guaranteed price for a different seller or fare.
    if isinstance(parts,dict):
        for k,label in (("departing","Ida"),("returning","Volta")):
            if isinstance(parts.get(k),list):
                note+=label+" (informação geral do itinerário, não necessariamente desta tarifa): "+ "; ".join(str(x) for x in parts[k])+". "
    fee_display=None
    if ft:
        if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?",ft):
            fee_display=money(float(ft))+" · primeira mala"
        elif re.fullmatch(r"(?:R\$|BRL)\s*[\d.,]+",ft):
            fee_display=ft+" · primeira mala"
    key=hashlib.sha256(("|".join(str(x.get("flight_number",""))+str(x.get("departure_airport",{}).get("time","")) for x in fs+bs)+"|"+seller+"|"+title).encode()).hexdigest()[:16]
    query="Flights from "+o+" to "+t+" departing "+od+" returning "+rd+" for 2 adults and 1 child"
    source="https://www.google.com/travel/flights?q="+urllib.parse.quote(query)+"&curr=BRL&hl=pt-BR"
    airlines=", ".join(dict.fromkeys(str(x.get("airline","Companhia não informada")) for x in fs+bs))
    # Operating carrier is not always supplied separately.
    return {"id":"api-"+key,"from":o,"to":t,"origin":AIRPORTS[o],"destination":AIRPORTS[t],"out":od,"back":rd,
      "price":round(total/3,2),"familyTotalBRL":total,"currency":"BRL","airline":airlines+" · "+seller,
      "tag":title,"note":"Preço pesquisado para 2 adultos e 1 criança; média por viajante, não tarifa individual. Ida: "+describe_flights(fs)+". Volta: "+describe_flights(bs)+". Chegada ao Brasil: "+date(bs[-1],"arrival")+". Operadora: conforme identificação da fonte; codeshare a confirmar.",
      "source":source,"quotedOn":STAMP,"status":"Consulta API · opção de reserva localizada","personalItem":pp,"cabinBag":cb,"checkedBag":ch,"checkedBagPriceLabel":ch,
      "bagFeeStatus":"Informação da opção de reserva; peso e sentido a confirmar" if ft else "Preço adicional de 23 kg não confirmado",
      "bagFeeNote":note,"bagFeeDisplay":fee_display,"bagEstimateSource":source}
def parse_html(h):
    m=re.search(r'(<script[^>]*id="reportData"[^>]*>)(.*?)(</script>)',h,re.S)
    if not m: raise RuntimeError("JSON do relatório ausente")
    return m,json.loads(m.group(2))
def save_html(h,m,d):
    payload=json.dumps(d,ensure_ascii=False,indent=2).replace("<",r"\u003c")
    FILE.write_text(h[:m.start(2)]+"\n"+payload+"\n"+h[m.end(2):],encoding="utf-8")
def main():
    global budget
    if not KEY: raise RuntimeError("Secret SERPAPI_KEY não disponível")
    if STAMP>"2026-12-31": print("Monitoramento encerrado em 31/12/2026"); return
    account=request("account.json",{})
    left=account.get("total_searches_left")
    if not isinstance(left,int): raise RuntimeError("Saldo da API não pôde ser validado")
    budget=min(LIMIT,max(0,left-20),max(0,230-int(account.get("this_month_usage",230))))
    if budget<3: raise RuntimeError("Saldo insuficiente; nenhuma pesquisa executada")
    h=FILE.read_text(encoding="utf-8"); m,d=parse_html(h)
    # Four rotating searches, with 3 complete itinerary/booking followups at most.
    pairs=[("2027-07-18","2027-08-02"),("2027-07-19","2027-08-03"),("2027-07-20","2027-08-03"),("2027-07-21","2027-08-04"),("2027-07-22","2027-08-04"),("2027-07-20","2027-08-04"),("2027-07-19","2027-08-02")]
    offset=TODAY.toordinal()%len(pairs)
    candidates=[]
    for i in range(min(4,max(1,budget-2))):
        od,rd=pairs[(offset+i)%len(pairs)]
        origins=("FLN,NVT,JOI,CWB" if i<2 else "FLN,POA,GRU,VCP")
        if i==0: origins="FLN"
        p={"departure_id":origins,"arrival_id":"LIS" if i==0 else "LIS,OPO,FAO","outbound_date":od,"return_date":rd}
        try:
            results=api(p)
        except RuntimeError as err:
            print("Consulta "+origins+" / "+p["arrival_id"]+": "+str(err),file=sys.stderr)
            if "limit" in str(err).lower() or "credits" in str(err).lower() or "api key" in str(err).lower(): raise
            continue
        for o in priced(results)[:8]:
            if o.get("departure_token"): candidates.append((o,p))
    if not candidates: raise RuntimeError("Nenhum voo com token de seleção; ver mensagens de cada consulta.")
    candidates.sort(key=lambda x:x[0]["price"])
    chosen=[]; seen=set()
    # Reserve one place for a direct FLN itinerary, if available.
    direct=next((x for x in candidates if len(x[0]["flights"])==1 and airport(x[0]["flights"][0],"departure")=="FLN"),None)
    for x in ([direct] if direct else [])+candidates:
        o,p=x
        token=o["departure_token"]
        if token not in seen: chosen.append(x); seen.add(token)
        if len(chosen)>=3: break
    fresh=[]
    for out,p in chosen:
        if used+2>budget: break
        ret=api({**p,"departure_token":out["departure_token"]})
        b=next((x for x in priced(ret) if x.get("booking_token") and valid_pair(out,x)),None)
        if not b: continue
        booking=api({**p,"booking_token":b["booking_token"]})
        opts=[x["together"] for x in booking.get("booking_options",[]) if not x.get("separate_tickets") and isinstance(x.get("together"),dict) and isinstance(x["together"].get("price"),(int,float)) and x["together"]["price"]>0]
        if not opts: continue
        opts.sort(key=lambda x:x["price"])
        selected=[opts[0]]
        bag=next((x for x in opts if "Incluída" in policy(x.get("baggage_prices",[]))[2]),None)
        if bag and bag is not opts[0]: selected.append(bag)
        for option in selected:
            fresh.append(make_offer(out,b,option,booking,p))
    # Keep prior references but explicitly distinguish older data; do not overwrite with guesses.
    prior=[o for o in d["offers"] if not o["id"].startswith("api-") or o["id"] not in {x["id"] for x in fresh}]
    for o in prior:
        o.pop("primary",None)
        if o["id"].startswith("api-") and o.get("quotedOn")!=STAMP: o["status"]="Consulta API anterior · reconfirmar"
    fresh=list({x["id"]:x for x in fresh}.values())
    fresh.sort(key=lambda x:x["familyTotalBRL"])
    if fresh: fresh[0]["primary"]=True
    elif prior: min(prior,key=lambda x:x["price"])["primary"]=True
    d["offers"]=fresh+prior[:12]
    d["updated"]=STAMP
    history={"date":TODAY.strftime("%d/%m/%Y"),"title":"Pesquisa SerpApi","detail":str(used)+" consultas; "+str(len(fresh))+" opções completas com vendedor e preço familiar"+(". Menor total: "+money(fresh[0]["familyTotalBRL"]) if fresh else ". Nenhuma opção completa recuperada; preços anteriores preservados")+". Franquia e taxas somente conforme a fonte; verificar checkout."}
    d["history"]=[x for x in d["history"] if not (x.get("date")==history["date"] and x.get("title")==history["title"])]+[history]
    save_html(h,m,d)
    print("Pesquisa concluída: "+str(used)+" consultas; "+str(len(fresh))+" ofertas completas.")
if __name__=="__main__":
    try: main()
    except Exception as e:
        print("Falha na pesquisa: "+str(e),file=sys.stderr)
        sys.exit(1)
