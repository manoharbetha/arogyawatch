export const el = id => document.getElementById(id)
export const diseases = {
  dengue:"Dengue", malaria:"Malaria", chikungunya:"Chikungunya",
  waterborne:"Waterborne illness", heat_illness:"Heat illness"
}
export const modes = {
  dataset:"Baseline", heavy_rainfall:"Heavy rainfall", heatwave:"Heatwave",
  disease_surge:"Disease surge", hospital_shortage:"Hospital shortage", custom:"Custom"
}
export const resources = {
  available_beds:"Beds", diagnostic_kits:"Diagnostic kits", medicine_units:"Medicine units"
}
const colors = {Normal:"normal",Watch:"watch","High Alert":"high",Critical:"critical",
                approved:"normal",dismissed:"neutral",pending:"watch"}
export function safe(value) {
  const span = document.createElement("span")
  span.textContent = value ?? "—"
  return span.innerHTML
}
export function phrase(text) {
  const label = String(text).replaceAll("_"," ")
  return label.charAt(0).toUpperCase()+label.slice(1)
}
export function date(value, time=false) {
  const options = {day:"numeric",month:"short",year:"numeric",timeZone:"Asia/Kolkata"}
  if (time) Object.assign(options,{hour:"2-digit",minute:"2-digit"})
  return new Date(value).toLocaleString("en-GB",options)
}
export function table(labels, rows) {
  const cells = (values,tag) => "<tr>"+values.map(v=>"<"+tag+">"+v+"</"+tag+">").join("")+"</tr>"
  return "<table><thead>"+cells(labels,"th")+"</thead><tbody>"+rows.map(r=>cells(r,"td")).join("")+"</tbody></table>"
}
export function pill(text) {
  return '<span class="pill '+(colors[text]||"neutral")+'">'+safe(phrase(text))+'</span>'
}
export function facts(pairs) {
  return '<div class="factGrid">'+pairs.map(([key,value])=>'<div><small>'+safe(key)+'</small><b>'+safe(value)+'</b></div>').join("")+'</div>'
}
export function detail(value) {
  if (typeof value === "string") return safe(value)
  return Object.entries(value).map(([name,amount])=>safe(phrase(name))+" "+safe(amount)).join(" · ")
}
export function modal(title,content) {
  el("modalTitle").textContent=title
  el("modalError").hidden=true
  el("modalContent").innerHTML=content
  if (!el("dialog").open) el("dialog").showModal()
  el("dialog").scrollTop=0
}

const paths = {
  grid:"M3 3H10V10H3Z M14 3H21V10H14Z M3 14H10V21H3Z M14 14H21V21H14Z",
  file:"M5 3H14L19 8V21H5Z M14 3V8H19 M9 12H15 M9 16H15",
  bell:"M4 18Q6 15 6 10A6 6 0 0 1 18 10Q18 15 20 18Z M10 21Q12 23 14 21 M12 2V4",
  external:"M14 3H21V10 M21 3L11 13 M10 5H4V20H19V14",
  refresh:"M20 4V10H14 M4 20V14H10 M20 10A8.3 8.3 0 0 0 5 7 M4 14A8.3 8.3 0 0 0 19 17",
  sliders:"M3 6H8 M12 6H21 M3 17H13 M17 17H21 M8 6a2 2 0 1 0 4 0a2 2 0 1 0 -4 0 M13 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0",
  info:"M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0 M12 11V16 M12 8V8.2",
  cloud:"M6 17A5 5 0 0 1 6 7A7 7 0 0 1 19 10A4 4 0 0 1 18 18H6Z",
  rain:"M6 15A4 4 0 0 1 6 7A6.5 6.5 0 0 1 18 8A3.6 3.6 0 0 1 19 15 M9 14L7 19 M14 14L11 21 M18 17L17 20",
  temperature:"M9 13V5a3 3 0 0 1 6 0V13A5 5 0 1 1 9 13 M12 10V18 M18 6H20 M18 10H20",
  cases:"M2 12H7L10 3L14 21L17 12H22",
  beds:"M2 4V20 M2 15H22V20 M3 10H21V15 M6 7H11V10",
  locate:"M4 12a8 8 0 1 0 16 0a8 8 0 1 0 -16 0 M12 1V6 M12 18V23 M1 12H6 M18 12H23",
  download:"M12 2V15 M7 10L12 15L17 10 M4 15V21H20V15"
}
export function icons() {
  document.querySelectorAll("[data-icon]").forEach(node=>{
    const canvas=document.createElement("canvas")
    canvas.className="icon"
    canvas.width=canvas.height=72
    canvas.setAttribute("aria-hidden","true")
    const context=canvas.getContext("2d")
    context.scale(3,3)
    context.lineWidth=1.8
    context.lineCap=context.lineJoin="round"
    context.strokeStyle=getComputedStyle(node).color
    context.stroke(new Path2D(paths[node.dataset.icon]))
    node.prepend(canvas)
    delete node.dataset.icon
  })
}

function metric(icon,title,number,unit,note,tint,shade) {
  return `<div class="metric">
    <div class="metricTop"><span class="symbol" style="--tint:${tint};--shade:${shade}" data-icon="${icon}"></span>${title}</div>
    <div class="metricValue">${safe(number)} <span>${unit}</span></div>
    <small>${safe(note)}</small></div>`
}
function compare(old,current,unit="") {
  const value = current == null ? "—" : current+unit
  return old == null || old === current ? value : old+" → "+value
}
function total(values) {
  return values.some(v=>v==null) ? null : values.reduce((sum,num)=>sum+num,0)
}

export function renderData(report) {
  const original=report.comparison?.original
  const week=report.latest_week
  const stock=report.hospital_readiness
  const demand=report.demand_forecast
  const cases=Object.values(report.disease_analysis)
  const latest=total(cases.map(c=>c.current))
  const previous=total(cases.map(c=>c.previous))
  const label = previous == null || latest == null ? "Incomplete reports" :
    (latest >= previous ? "+" : "") + (latest-previous)+" vs previous week"
  const stockNote=stock.total_beds ? stock.occupied_beds+" of "+stock.total_beds+" occupied" : "Capacity unavailable"
  el("metrics").innerHTML =
    metric("cases","Weekly cases",latest,"",label,"#e6f6f2","#087c6a")+
    metric("temperature","Avg. temperature",week?.mean_c,"°C",week?week.hot_days+" days at or above 40°C":"Week incomplete","#fff1e6","#ce6325")+
    metric("rain","Total rainfall",week?.rain_mm,"mm","Last 7 days in dataset","#e9f3ff","#3576c1")+
    metric("beds","Available beds",stock.available_beds,"",stockNote,"#f0edff","#6853bd")
  el("scores").innerHTML=Object.entries(report.risk_summary).map(([key,risk])=>{
    const old=original?.risk[key].score
    return `<button class="score ${colors[risk.band] || "neutral"}" data-disease="${key}">
      <span class="riskName">${diseases[key]}<strong>${compare(old,risk.score)}</strong>${pill(risk.band)}</span>
      <div class="track"><div style="width:${risk.score ?? 0}%"></div></div></button>`
  }).join("")
  el("caseList").innerHTML=table(["Condition","Previous","Latest","Change"],
    Object.entries(report.disease_analysis).map(([key,item])=>[diseases[key],safe(item.previous),safe(item.current),
      item.growth_pct==null ? "—" : (item.growth_pct>0?"+":"")+item.growth_pct+"%"]))
  el("capacity").innerHTML=facts([["Bed occupancy",stock.occupancy_pct==null?"—":stock.occupancy_pct+"%"],
    ["Available staff",stock.staff_available],["Clinic visits",demand.clinic_visits],["Admissions",demand.admissions]])
  el("needs").innerHTML=table(["Resource","Available","Required","Shortage"],Object.entries(resources).map(([key,label])=>[
    label,compare(original?.inventory?.[key],stock[key]),safe(demand.required?.[key]),
    '<strong class="'+(report.shortages?.[key]?"deficit":"")+'">'+compare(original?.shortages?.[key],report.shortages?.[key])+'</strong>']))
  const history=report.weather_analysis
  el("weather").innerHTML=facts([["Lowest",history.minimum_c+" °C"],["Highest",history.maximum_c+" °C"],
    ["Avg. humidity",history.average_humidity_pct+"%"],["Total rainfall",history.total_rain_mm+" mm"],
    ["Heavy rain days",history.heavy_rain_days],["Longest hot streak",history.longest_hot_streak_days+" days"]])
  el("actions").innerHTML=table(["Recommended action","Priority","Department","Review within"],
    report.preventive_actions.map(a=>[safe(phrase(a.action)),pill(a.priority),safe(a.responsible_department),safe(a.review_within)]))
  const findings=report.anomalies.findings
  el("anomalyTitle").textContent="Data checks · "+findings.length+" findings"
  el("anomalies").innerHTML='<p>'+safe(history.records)+" valid weather records · "+
    safe(report.dataset_summary.duplicate_records)+" duplicates · "+safe(report.dataset_summary.missing_days)+" missing days</p>"+
    findings.map(({reason,...evidence})=>'<p><b>'+safe(reason)+'</b> · '+detail(evidence)+'</p>').join("")+
    '<h3>Simulated sources</h3><p>'+safe([report.dataset_summary.filename,...Object.keys(report.data_sources.supplementary_simulated)].join(" · "))+'</p>'
  el("traceTitle").textContent="LangGraph execution · "+report.execution.length+" steps"
  el("trace").innerHTML=table(["Workflow step","Input","Status","Duration (ms)"],
    report.execution.map(step=>[safe(phrase(step.node)),safe(step.input_source),safe(step.status),step.duration_ms]))
  icons()
  chart(report)
}

export function chart(report) {
  const key=el("trend").value
  const series=Object.values(report.case_history)
  const values=key?report.case_history[key]:series[0].map((_,i)=>total(series.map(arr=>arr[i])))
  const max=Math.max(1,...values)
  el("chart").innerHTML=values.map((v,i)=>{
    const day=new Date(report.case_week_ending)
    day.setUTCDate(day.getUTCDate()-7*(values.length-1-i))
    const label=day.toLocaleString("en-GB",{month:"short",day:"numeric",timeZone:"UTC"})
    return '<div class="column"><b>'+safe(v)+'</b><i style="height:'+Math.round(85*v/max)+'px"></i><small>'+label+'</small></div>'
  }).join("")
}

export function scoreDetails(report,key) {
  const score=report.risk_scores[key]
  const labels={rain:"Rainfall",humidity:"Humidity",warmth:"Temperature",hot_days:"Hot days",growth:"Weekly growth",above_history:"Above historical mean"}
  const rows=Object.entries(score.weights).filter(([,w])=>w).map(([factor,weight])=>[
    labels[factor],safe(score.normalized_factors[factor]?.toFixed(3)),weight,safe(score.contributions[factor]?.toFixed(2))])
  modal(diseases[key]+" · "+(score.score ?? "—")+" / 100",
    '<p>Each factor is scaled to 0–1 and multiplied by its weight. The contributions add up to the index.</p>'+
    table(["Factor","Scaled","Weight","Points"],rows)+
    '<p>Weekly rainfall reaches its maximum contribution at 140 mm. Temperature scales from 25 to 45°C and humidity from 40 to 90%. Hot days count days at or above 40°C.</p>'+
    '<p>Case growth compares this week with the previous week and the historical mean. A doubling gives full points. Missing factors are excluded and the remaining weights are rescaled.</p>'+
    '<div class="callout">Normal below 30 · Watch from 30 · High Alert from 60 · Critical from 80</div><p>Prototype index using simulated data. These scores have no clinical validation.</p>')
}
