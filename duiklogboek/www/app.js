"use strict";
const byId = id => document.getElementById(id);
const rows = byId("rows");
let subsurface = null;
let revision = 0;

function readSubsurface(text) {
  const doc = new DOMParser().parseFromString(text, "application/xml");
  if (doc.querySelector("parsererror") || doc.documentElement.tagName !== "divelog") {
    throw Error("Dit bestand is geen Subsurface XML-logboek.");
  }
  const sites = new Map(Array.from(doc.querySelectorAll("divesites > site"), s =>
    [s.getAttribute("uuid"), s.getAttribute("name")]));
  return Array.from(doc.querySelectorAll("dive"), el => {
    const dc = el.querySelector("divecomputer");
    const attr = name => el.getAttribute(name) || dc?.getAttribute(name) || "";
    const duration = attr("duration").match(/^(\d+):(\d+)\s*min/);
    const depth = el.querySelector("depth[max]")?.getAttribute("max") || "";
    return {date:attr("date"), time:attr("time").slice(0,5),
      site:sites.get(attr("divesiteid")) || el.querySelector("location")?.textContent || "",
      minutes:duration ? String(Math.round(Number(duration[1]) + Number(duration[2])/60)) : "",
      depth:/^[\d.]+\s*m$/.test(depth) ? String(parseFloat(depth)) : ""};
  });
}
function readPadi(text) {
  const dives = [];
  for (const [index,line] of text.split(/\r?\n/).entries()) {
    if (!line.trim()) continue;
    const fields = line.split("\t").map(x => x.trim());
    const [date, time="", site="", minutes="", rawDepth=""] = fields;
    const depth = rawDepth.replace(",",".");
    const parsedDate = new Date(date+"T00:00:00Z");
    if (fields.length > 5 || !/^\d{4}-\d\d-\d\d$/.test(date) || isNaN(parsedDate) ||
        parsedDate.toISOString().slice(0,10) !== date ||
        (time && !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) ||
        (minutes && !/^\d+$/.test(minutes)) || (depth && !/^\d+(\.\d+)?$/.test(depth))) {
      throw Error("Controleer regel "+(index+1)+" van de PADI-lijst. Gebruik JJJJ-MM-DD en UU:MM.");
    }
    dives.push({date,time,site,minutes,depth});
  }
  return dives;
}
function describe(d) {
  return [d.date,d.time,d.site,d.minutes && d.minutes+" min",d.depth && d.depth+" m"].filter(Boolean).join(" · ");
}
function download(name, text, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text],{type}));
  link.download = name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
function makeList(parent,title) {
  const heading = document.createElement("h3");
  heading.textContent = title;
  const list = document.createElement("ul");
  parent.append(heading,list);
  return list;
}
function render() {
  const results = byId("results");
  results.replaceChildren();
  if (!subsurface) return;
  let padi;
  try { padi = readPadi(rows.value); }
  catch(e) { byId("status").textContent=e.message; return; }
  byId("status").textContent = subsurface.length+" in Subsurface · "+padi.length+" ingevoerd uit PADI";
  const indexed = dives => {
    const dates = new Map();
    for (const dive of dives) {
      if (!dates.has(dive.date)) dates.set(dive.date,[]);
      dates.get(dive.date).push(dive);
    }
    return dates;
  };
  const subDays = indexed(subsurface), padiDays = indexed(padi);
  const matched = new Set(), selected = new Set();
  const candidates = makeList(results,"PADI → Subsurface");
  for (const d of padi) {
    const sameDay = subDays.get(d.date) || [];
    const peers = padiDays.get(d.date);
    const exact = sameDay.filter(s => d.time && s.time === d.time);
    const unique = d.time && peers.filter(p=>p.time===d.time).length === 1;
    const s = exact[0];
    const compatible = (field,tolerance) => !s[field] || !d[field] || Math.abs(Number(s[field])-Number(d[field])) <= tolerance;
    if (unique && exact.length===1 && compatible("minutes",1) && compatible("depth",0.5) &&
        (!s.site || !d.site || s.site.trim().toLowerCase()===d.site.trim().toLowerCase())) {
      matched.add(s);
      continue;
    }
    const review = sameDay.length || !unique;
    const li = document.createElement("li"), label = document.createElement("label");
    const check = document.createElement("input");
    check.type="checkbox";
    check.disabled=!d.time;
    check.checked=Boolean(d.time && !review);
    if(check.checked) selected.add(d);
    check.onchange=()=>{ if(check.checked) selected.add(d); else selected.delete(d); };
    label.append(check,describe(d)+(check.disabled ? " — vul de starttijd in voor export" : review ? " — eerst vergelijken" : ""));
    li.append(label);
    candidates.append(li);
  }
  const button = document.createElement("button");
  button.textContent="Exporteer aangevinkte duiken voor Subsurface";
  button.onclick=()=>{
    if(!selected.size){byId("status").textContent="Vink eerst een duik aan.";return;}
    const doc = new DOMParser().parseFromString('<divelog program="subsurface" version="2"><dives/></divelog>',"application/xml");
    for (const d of selected) {
      const el = doc.createElement("dive");
      el.setAttribute("date",d.date); el.setAttribute("time",d.time+":00");
      if(d.minutes) el.setAttribute("duration",d.minutes+":00 min");
      if(d.site){const loc=doc.createElement("location");loc.textContent=d.site;el.append(loc);}
      if(d.depth){const depth=doc.createElement("depth");depth.setAttribute("max",d.depth+" m");el.append(depth);}
      doc.querySelector("dives").append(el);
    }
    download("duiken-voor-subsurface.xml",new XMLSerializer().serializeToString(doc),"application/xml");
  };
  if(candidates.children.length) results.append(button);
  else candidates.textContent="Geen ontbrekende PADI-duiken gevonden.";
  const list = makeList(results,"Subsurface → PADI");
  for (const d of subsurface) {
    if(matched.has(d)) continue;
    const li=document.createElement("li");
    li.textContent=describe(d)+(padiDays.has(d.date) ? " — vergelijk met de PADI-duiken op deze datum" : " — ontbreekt in de ingevoerde PADI-lijst");
    list.append(li);
  }
  if(!list.children.length) list.textContent="Alle Subsurface-duiken zijn teruggevonden.";
}
byId("xml").onchange=async e=>{
  const id=++revision;
  subsurface=null; byId("results").replaceChildren();
  byId("status").textContent="Open je Subsurface-logboek om te beginnen.";
  const file=e.target.files[0];
  if(!file) return;
  try {
    const dives=readSubsurface(await file.text());
    if(id!==revision) return;
    subsurface=dives; byId("xmlStatus").textContent=file.name; render();
  } catch(err){if(id===revision) byId("xmlStatus").textContent=err.message;}
};
byId("entry").onsubmit=e=>{
  e.preventDefault();
  const data=new FormData(e.target);
  const line=["date","time","site","minutes","depth"].map(k=>data.get(k).replace(/\s+/g," ").trim()).join("\t");
  rows.value += (rows.value && !rows.value.endsWith("\n") ? "\n" : "")+line;
  e.target.reset(); render();
};
rows.oninput=render;
byId("backup").onclick=()=>download("padi-duiken.tsv",rows.value,"text/tab-separated-values");
byId("restore").onchange=async e=>{
  const file=e.target.files[0]; if(!file)return;
  try {
    const text=await file.text(); readPadi(text);
    if(rows.value.trim() && !confirm("De huidige PADI-lijst vervangen door dit bestand?"))return;
    rows.value=text; render();
  } catch(err){byId("status").textContent=err.message;}
  finally {e.target.value="";}
};
