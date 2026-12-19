import {el, diseases, modes, safe, phrase, date, table, pill, facts, detail, modal, icons, renderData, chart, scoreDetails} from "./ui.js"
import {regionalMap} from "./map.js"

let current, drawMap, session, requestVersion=0
const dialog=el("dialog")
const defaultDistrict="Guntur"

async function api(route, body) {
  const options = body == null ? {} : {
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)
  }
  const response=await fetch("/api/v1/"+route,options)
  if (!response.ok) {
    if (response.status===401 || (response.status===403 && route==="session")) {
      if (dialog.open) dialog.close()
      document.body.classList.add("locked")
      el("loginForm").hidden=false
    }
    const data=await response.json().catch(()=>({}))
    const problem=data.detail
    const message=problem?.execution?.at(-1)?.error || problem?.[0]?.msg
    throw new Error(message || (typeof problem==="string"?problem:"Request failed. Check the server."))
  }
  return response.json()
}

function notice(message="",error=false) {
  const area=el("message")
  area.hidden=!message
  area.className=error?"error":""
  area.textContent=message
}

function selectOptions(labels,first) {
  return (first?'<option value="">'+first+'</option>':"")+
    Object.entries(labels).map(([key,label])=>'<option value="'+key+'">'+safe(label)+'</option>').join("")
}

function route(hash) {
  if (location.hash===hash) loadPage()
  else location.hash=hash
}
function dashboard(name){
  route("#dashboard/"+name)
}
function showPage(section) {
  for (const link of document.querySelectorAll("nav a")) link.classList.toggle("active",link.hash==="#"+section)
  el("dashboard").hidden=section!=="dashboard"
  el("library").hidden=section==="dashboard"
}

async function updateCount() {
  const reports=await api("reports")
  const n=reports.reduce((total,item)=>total+item.pending_reviews,0)
  el("pending").textContent=n
  el("pending").hidden=!n
}

function display(report, archived=false) {
  current=report
  const dataset=report.dataset_summary
  el("district").value=report.district
  el("districtName").textContent=report.district+" district"
  el("period").textContent="Andhra Pradesh   ·   "+dataset.date_range.map(day=>date(day)).join(" – ")+"   ·   "+dataset.valid_records+" daily records"
  const original=report.comparison?.original
  const banner=el("context")
  banner.hidden=!original && !archived
  if (!banner.hidden) {
    let summary=archived?"Saved "+date(report.saved_at,true)+" IST":""
    if (original) {
      const week=report.latest_week
      const before=original.week
      const changes=[]
      if (before && week) {
        for (const [key,label,unit] of [["rain_mm","Rain"," mm"],["mean_c","Temperature"," °C"],["humidity_pct","Humidity","%"],["hot_days","Hot days",""]]) {
          if (before[key]!==week[key]) changes.push(label+" "+before[key]+" → "+week[key]+unit)
        }
      }
      for (const [key,number] of Object.entries(original.weekly_cases)) {
        const updated=report.disease_analysis[key].current
        if (number!==updated) changes.push(diseases[key]+" "+number+" → "+updated)
      }
      if (original.inventory?.available_beds!==report.hospital_readiness.available_beds)
        changes.push("Beds "+original.inventory?.available_beds+" → "+report.hospital_readiness.available_beds)
      if (original.inventory?.medicine_units!==report.hospital_readiness.medicine_units)
        changes.push("Medicine units "+original.inventory?.medicine_units+" → "+report.hospital_readiness.medicine_units)
      summary=[summary,...changes].filter(Boolean).join(" · ") || "No input changes"
    }
    banner.innerHTML='<div><b>'+safe(modes[report.mode])+(original?" · Baseline → scenario":" · Saved report")+'</b><p>'+safe(summary)+'</p></div><button id="baseline">Back to baseline</button>'
    el("baseline").onclick=()=>dashboard(report.district)
  }
  el("analysis").hidden=false
  el("savedInfo").textContent=(session.role==="demo"?"Saved locally":"Saved in Supabase")+" · "+date(report.saved_at,true)+" IST · "+report.pending_reviews+" pending reviews"
  renderData(report)
  drawMap(report)
}

async function loadPage() {
  const version=++requestVersion
  const [page,id]=location.hash.slice(1).split("/")
  const section=["reports","alerts"].includes(page)?page:"dashboard"
  dialog.close()
  showPage(section)
  notice()
  if (section==="dashboard") {
    el("run").disabled=el("simulate").disabled=true
    el("analysis").hidden=true
    const district=page==="dashboard" && id ? id : defaultDistrict
    el("period").textContent="Loading district analysis…"
    if (page!=="report") {
      el("district").value=district
      el("districtName").textContent=district+" district"
    }
  }
  try {
    if (section==="dashboard") {
      const report=await api(page==="report"?"reports/"+encodeURIComponent(id):"report/"+encodeURIComponent(id||defaultDistrict))
      if(version!==requestVersion) return
      display(report,page==="report")
      window.scrollTo(0,0)
    } else {
      await library(section,id,version)
    }
    if (version===requestVersion) await updateCount()
  } catch(error) {
    if(version===requestVersion) {
      notice(error.message,true)
      el("period").textContent="Choose a district to reload."
    }
  } finally {
    if (version===requestVersion) {
      el("run").disabled=false
      el("simulate").disabled=el("analysis").hidden
    }
  }
}

async function analyze(body) {
  const district=el("district").value
  if(!district) return
  const version=++requestVersion
  const scenario=body.mode!=="dataset"
  const button=scenario?el("apply"):el("run")
  button.disabled=true
  el("modalError").hidden=true
  if(!scenario) notice("Running district analysis…")
  try {
    const report=await api((scenario?"simulate/":"analyze/")+district,body)
    if(version!==requestVersion) return
    dialog.close()
    history.replaceState(null,"",scenario?"#report/"+report.report_id:"#dashboard/"+district)
    display(report)
    notice()
    window.scrollTo(0,0)
    await updateCount()
  } catch(error) {
    if(version===requestVersion) showError(error)
  } finally {
    button.disabled=false
  }
}

function showError(error) {
  if(!dialog.open) return notice(error.message,true)
  el("modalError").hidden=false
  el("modalError").textContent=error.message
}

function scenarioForm() {
  const presets={
    heavy_rainfall:["extra_rain_mm","Extra rain per day (mm)",35,0.01,500],
    heatwave:["heatwave_c","Daily temperature floor (°C)",45,40,60],
    disease_surge:["case_multiplier","Weekly case multiplier",3,1.01,20],
    hospital_shortage:["remaining_fraction","Share of beds and stock retained (0 to 0.99)",0.05,0,0.99]
  }
  const fields=[
    ["temperature_c","Daily °C","",-50,60],["humidity_pct","Humidity (%)","",0,100],
    ["rain_mm","Rain per day (mm)","",0,1000],["available_beds","Available beds","",0,100000,1],
    ["case_count","Weekly cases","",0,1000000,1],["medicine_units","Medicine units","",0,1000000,1]
  ]
  const choices={...modes}
  delete choices.dataset
  modal("Simulate · "+current.district,`
    <p>Each simulation starts from the district's original data. Weather edits cover the latest seven days. Case changes apply to the last weekly report.</p>
    <form id="scenario">
      <label>Scenario<select name="mode" id="scenarioMode">${selectOptions(choices)}</select></label>
      <div id="options"></div>
      <div class="formActions"><button class="primary" id="apply">Run simulation</button></div>
    </form>`)
  function field([name,label,value,min,max,step="any"]) {
    return `<label>${label}<input type="number" name="${name}" value="${value}" min="${min}" max="${max}" step="${step}" placeholder="Keep original" ${value===""?"":"required"}></label>`
  }
  const input=el("scenarioMode")
  input.onchange=()=>{
    el("modalError").hidden=true
    el("options").innerHTML=input.value==="custom"?
      fields.map(field).join("")+'<label>Disease<select name="disease">'+selectOptions(diseases)+'</select></label>':
      field(presets[input.value])
  }
  input.onchange()
  el("scenario").onsubmit=e=>{
    e.preventDefault()
    const body={}
    for(const [key,value] of new FormData(e.target)) {
      if(value!=="") body[key]=["disease","mode"].includes(key)?value:Number(value)
    }
    analyze(body)
  }
}

async function library(section,id,version) {
  const review=section==="alerts"
  const focus=review && id
  const district=el("districtFilter")
  const status=el("statusFilter")
  el("libraryTitle").textContent=review?"Alert review":"Saved reports"
  el("libraryInfo").textContent=review?"Internal demo decisions only. No messages or orders are sent.":"Each distinct result is stored in "+session.storage+". Identical runs reuse the same report."
  status.hidden=!review
  district.hidden=Boolean(focus)
  el("focusReport").hidden=true
  el("records").innerHTML='<p class="empty">Loading…</p>'
  const params=new URLSearchParams()
  if (!focus && district.value) params.set("district",district.value)
  if (review && status.value) params.set("status",status.value)
  let records=await api(section+"?"+params)
  if (version!==requestVersion) return
  if (focus) {
    records=records.filter(row=>row.report_id===id)
    el("focusReport").hidden=false
    el("focusReport").innerHTML='<b>Reviewing one saved report</b><button id="allReports">All alerts</button>'
    el("allReports").onclick=()=>route("#alerts")
  }
  const view=el("records")
  if (!records.length) {
    view.innerHTML='<p class="empty">'+(review?"No alerts match this filter.":"Open a district and run an analysis to save a report.")+'</p>'
    return
  }
  function header(row) {
    return '<b>'+safe(row.district)+'</b><small>'+safe(modes[row.mode])+'</small><small>'+date(row.saved_at,true)+' IST</small>'
  }
  if (review) {
    view.innerHTML=table(["District","Recommended action","Priority","Status",""],records.map((a,i)=>[
      header(a),'<strong>'+safe(phrase(a.description))+'</strong><small>'+safe(a.department)+' · '+safe(a.review_within)+'</small>',
      pill(a.priority),pill(a.status),'<button data-alert="'+i+'">'+(a.status==="pending" && session.role!=="analyst"?"Review":"Details")+'</button>']))
    view.querySelectorAll("[data-alert]").forEach(button=>{
      button.onclick=()=>reviewDialog(records[Number(button.dataset.alert)])
    })
  } else {
    view.innerHTML=table(["District","Analysis summary","Pending alerts",""],records.map(row=>[
      header(row),safe(row.summary),row.pending_reviews+" / "+row.alert_count,
      '<button data-report="'+row.report_id+'">Open report</button>']))
    view.querySelectorAll("[data-report]").forEach(button=>{
      button.onclick=()=>route("#report/"+button.dataset.report)
    })
  }
}

function reviewDialog(alert) {
  const path="reports/"+alert.report_id+"/alerts/"+alert.id+"/review"
  const info=`<p>${safe(alert.district)} · ${modes[alert.mode]} · ${safe(alert.priority)}</p>
    <h3>${safe(phrase(alert.description))}</h3>
    <p>${safe(alert.department)} · Review within ${safe(alert.review_within)}</p>
    <div class="callout">${detail(alert.evidence)}</div>
    <a href="#report/${alert.report_id}">View source report ↗</a>`
  if (alert.status!=="pending") {
    modal("Review details",info+'<h3>'+safe(phrase(alert.status))+' by '+safe(alert.reviewer)+'</h3><p>'+date(alert.reviewed_at,true)+' IST</p><p>'+safe(alert.note)+'</p>')
    return
  }
  if (session.role==="analyst") {
    modal("Pending review",info+"<p>Only a reviewer can approve or dismiss this alert.</p>")
    return
  }
  modal("Review alert",info+`<form id="decision">
    ${session.role==="demo"?'<label>Reviewer name<input name="reviewer" required maxlength="80" autocomplete="off"></label>':'<p>Reviewing as '+safe(session.display_name)+'</p>'}
    <label>Review note (optional)<textarea name="note" rows="3" maxlength="500"></textarea></label>
    <p>Submit a final decision for this simulated alert. It will be saved with this report.</p>
    <div class="formActions"><button type="button" id="dismiss">Dismiss</button>
    <button type="button" id="approve" class="primary">Approve</button></div></form>`)
  const form=el("decision")
  form.onsubmit=e=>e.preventDefault()
  async function record(status) {
    if (!form.reportValidity()) return
    const data=Object.fromEntries(new FormData(form))
    el("approve").disabled=el("dismiss").disabled=true
    try {
      await api(path,{...data,status})
      await loadPage()
      notice("Review recorded · "+phrase(status))
    } catch(error) {
      showError(error)
      el("approve").disabled=el("dismiss").disabled=false
    }
  }
  el("dismiss").onclick=()=>record("dismissed")
  el("approve").onclick=()=>record("approved")
}

async function forecast() {
  const district=current.district
  modal("Forecast · "+district,"<p>Requesting Open-Meteo…</p>")
  try {
    const data=await api("weather/"+district+"?mode=live")
    if (!dialog.open || el("modalTitle").textContent!=="Forecast · "+district) return
    const now=data.current
    const source=data.source==="live"?"Live · Open-Meteo":"Simulated fallback · "+data.fallback_reason
    modal("Forecast · "+district,'<p>'+safe(source)+'</p><p>'+safe(now.time.replace("T"," "))+' IST</p>'+
      facts([["Temperature",now.temperature_c+" °C"],["Humidity",now.humidity_pct+"%"],["7-day rain",data.forecast.rain_mm+" mm"]])+
      table(["Day","Low °C","High °C","Rain (mm)"],data.forecast.days.map(d=>[date(d.date),d.min_c,d.max_c,d.rain_mm]))+
      '<p>The health analysis uses the historical sample period. <a href="https://open-meteo.com/" target="_blank" rel="noopener">Weather by Open-Meteo</a></p>')
  } catch(error) { showError(error) }
}

async function start() {
  icons()
  el("run").disabled=el("simulate").disabled=true
  const [outlineResponse,overview]=await Promise.all([fetch("/map/region.json"),api("overview")])
  if(!outlineResponse.ok) throw new Error("Map data unavailable")
  drawMap=regionalMap(await outlineResponse.json(),overview.districts,dashboard)
  const names=Object.fromEntries(overview.districts.map(item=>[item.district,item.district]))
  el("district").innerHTML=selectOptions(names)
  el("districtFilter").innerHTML=selectOptions(names,"All districts")
  el("trend").innerHTML=selectOptions(diseases,"All conditions")
  el("district").onchange=e=>dashboard(e.target.value)
  el("trend").onchange=()=>chart(current)
  el("statusFilter").onchange=el("districtFilter").onchange=loadPage
  el("run").onclick=()=>analyze({mode:"dataset"})
  el("simulate").onclick=scenarioForm
  el("close").onclick=()=>dialog.close()
  el("live").onclick=forecast
  el("reviewThis").onclick=()=>{
    el("statusFilter").value=""
    route("#alerts/"+current.report_id)
  }
  el("scores").onclick=e=>{
    const button=e.target.closest("[data-disease]")
    if (button) scoreDetails(current,button.dataset.disease)
  }
  el("how").onclick=()=>scoreDetails(current,"dengue")
  el("demand").onclick=()=>{
    const demand=current.demand_forecast
    modal("Next week’s demand",demand.required?
      '<p>'+safe(demand.formula)+'</p>'+table(["Scenario assumption","Value"],Object.entries(demand.assumptions).map(([k,v])=>[phrase(k),v]))+
      '<p>Simultaneous beds equal estimated admissions × length of stay ÷ 7, rounded up. A shortage is the extra amount needed after subtracting available stock.</p>':
      '<p>'+safe(demand.reason)+'</p>')
  }
  el("download").onclick=async()=>{
    try {
      const snapshot=await api("reports/"+current.report_id)
      const file=new Blob([JSON.stringify(snapshot,null,2)],{type:"application/json"})
      const link=document.createElement("a")
      link.href=URL.createObjectURL(file)
      link.download=snapshot.district+"-"+snapshot.mode+"-"+snapshot.report_id+".json"
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),10000)
    } catch(error){notice(error.message,true)}
  }
  el("print").onclick=()=>window.print()
  window.addEventListener("hashchange",loadPage)
  await loadPage()
}
async function openWorkspace() {
  try {
    session=await api("session")
  } catch(error) {
    el("loginStatus").textContent=error.message
    return
  }
  el("storage").textContent=session.storage
  el("swaggerLink").hidden=!session.swagger
  if (session.role!=="demo") {
    el("account").hidden=false
    el("identity").textContent=session.display_name+" · "+phrase(session.role)+" · "+session.storage
  }
  document.body.classList.remove("locked")
  start().catch(error=>notice(error.message,true))
}

el("loginForm").onsubmit=async event=>{
  event.preventDefault()
  const form=event.currentTarget
  el("signIn").disabled=true
  try {
    await api("session",Object.fromEntries(new FormData(form)))
    location.reload()
  } catch(error) {
    el("loginStatus").textContent=error.message
    form.elements.password.value=""
    el("signIn").disabled=false
  }
}

el("signOut").onclick=async()=>{
  try {
    const response=await fetch("/api/v1/session",{method:"DELETE"})
    if (!response.ok) throw new Error()
    history.replaceState(null,"","/demo")
    location.reload()
  } catch {
    notice("Sign out failed. Check your connection and try again.",true)
  }
}

openWorkspace()
