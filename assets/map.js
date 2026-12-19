// Project longitude and latitude to a small regional map using a fixed reference latitude.
const longitudeScale = Math.cos(16 * Math.PI / 180)
const home = { longitude:80.94, latitude:15.88, zoom:1 }
const bands = {Normal:"normal", Watch:"watch", "High Alert":"high", Critical:"critical"}

export function regionalMap(outlines, districts, selectDistrict) {
  const map = document.getElementById("map")
  const canvas = document.getElementById("region")
  const layer = document.getElementById("layer")
  const pins = document.getElementById("pins")
  const view = {...home}
  let report, scale, drag

  function draw() {
    if (!report || !map.clientWidth) return
    const w = map.clientWidth, h = map.clientHeight
    const pixelRatio = window.devicePixelRatio || 1
    canvas.width = w * pixelRatio
    canvas.height = h * pixelRatio
    const ctx = canvas.getContext("2d")
    ctx.scale(pixelRatio, pixelRatio)
    scale = Math.min(w / 9.35, h / 7.1) * view.zoom
    const x = lon => w / 2 + (lon - view.longitude) * scale * longitudeScale
    const y = lat => h / 2 + (view.latitude - lat) * scale

    ctx.fillStyle = "#dceff5"
    ctx.fillRect(0,0,w,h)
    const land = new Path2D()
    const state = new Path2D()
    for (const [name, rings] of Object.entries(outlines)) {
      const path = name === "Andhra Pradesh" ? state : land
      for (const ring of rings) {
        path.moveTo(x(ring[0][0]),y(ring[0][1]))
        for (const [lon,lat] of ring) path.lineTo(x(lon),y(lat))
        path.closePath()
      }
    }
    ctx.lineJoin = "round"
    for (const width of [40,24,10]) {
      ctx.strokeStyle = "#f8ffff42"
      ctx.lineWidth = width
      ctx.stroke(state)
      ctx.stroke(land)
    }
    ctx.fillStyle = "#f2f3ea"
    ctx.strokeStyle = "#cdd5cd"
    ctx.lineWidth = 1.25
    ctx.fill(land)
    ctx.stroke(land)
    ctx.fillStyle = "#bcdfd1"
    ctx.fill(state)
    ctx.strokeStyle = "#669f90"
    ctx.lineWidth = 1.4
    ctx.stroke(state)

    ctx.textAlign = "center"
    ctx.font = "600 10px Segoe UI, sans-serif"
    ctx.fillStyle = "#87948b"
    ctx.fillText("T E L A N G A N A", x(79.5), y(17.78))
    ctx.fillText("O D I S H A",x(83.05),y(18.99))
    ctx.fillText("T A M I L   N A D U",x(78.65),y(12.85))
    if (w > 470) ctx.fillText("K A R N A T A K A",x(75.85),y(15.35))
    ctx.font = "italic 15px Georgia, serif"
    ctx.fillStyle = "#6894a7"
    ctx.fillText("Bay of Bengal",x(82.6),y(14.25))
    if (w > 420) {
      ctx.fillStyle = "#437d70"
      ctx.font = "600 10px Segoe UI, sans-serif"
      ctx.fillText("ANDHRA PRADESH",x(78.74),y(14.59))
    }
    for (const item of districts) {
      const active = report.district === item.district
      const scores = active ? report.risk_summary : item.risk
      const week = active ? report.latest_week : item.week
      const beds = active ? report.hospital_readiness.available_beds : item.available_beds
      const top = Object.values(scores || {}).sort((a,b)=> b.score - a.score)[0]
      const risk = layer.value === "risk"
      const value = layer.value === "beds" ? beds : week?.rain_mm
      const unit = layer.value === "beds" ? " beds" : " mm"
      const button = pins.querySelector('[data-name="'+item.district+'"]')
      const [lat,lon] = item.coordinates
      const placement = {Guntur:"above", Krishna:"", Kurnool:"below", Visakhapatnam:"left", Nellore:""}
      button.className = ["pin",risk ? bands[top?.band] || "neutral":"neutral",
                          placement[item.district],active ? "selected":""].join(" ")
      button.style.left = x(lon)+"px"
      button.style.top = y(lat)+"px"
      button.setAttribute("aria-pressed",String(active))
      const metric = risk ? top?.band : value == null ? null : value+unit
      button.title = item.district+" · "+(metric||"Unavailable")
      button.firstChild.textContent = item.district+(risk?"":" · "+(metric||"—"))
    }
    const legend = document.getElementById("legend")
    legend.replaceChildren()
    if (layer.value === "risk") {
      for (const [name,color] of Object.entries(bands)) {
        const key = document.createElement("span")
        key.className = color
        key.innerHTML = '<i class="dot"></i>'+name
        legend.append(key)
      }
    } else {
      legend.textContent = layer.value === "beds" ? "Available beds by district" : "Total rainfall in the final seven days"
    }
  }

  for (const item of districts) {
    const button = document.createElement("button")
    button.dataset.name = item.district
    button.append(document.createElement("span"))
    button.onclick = () => selectDistrict(item.district)
    pins.append(button)
  }
  function reset(){
    Object.assign(view,home)
    draw()
  }
  function zoom(factor){
    view.zoom = Math.min(4,Math.max(1,view.zoom*factor))
    if (view.zoom === 1) reset()
    else draw()
  }
  document.getElementById("reset").onclick = reset
  document.getElementById("zoomIn").onclick = () => zoom(1.35)
  document.getElementById("zoomOut").onclick = () => zoom(1/1.35)
  layer.onchange = draw
  canvas.style.touchAction = "none"
  canvas.onpointerdown = e => {
    canvas.setPointerCapture(e.pointerId)
    drag = {x:e.clientX,y:e.clientY,...view}
  }
  canvas.onpointermove = e => {
    if (!drag) return
    view.longitude = Math.min(84, Math.max(77, drag.longitude - (e.clientX-drag.x)/scale/longitudeScale))
    view.latitude = Math.min(19, Math.max(13, drag.latitude + (e.clientY-drag.y)/scale))
    draw()
  }
  canvas.onlostpointercapture = () => { drag = null }
  new ResizeObserver(draw).observe(map)
  return next => {
    if (next.district !== report?.district) Object.assign(view,home)
    report = next
    draw()
  }
}
