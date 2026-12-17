"use strict";
const $ = selector => document.querySelector(selector);
const number = n => n.toLocaleString("en-US");
const date = iso => new Date(iso + "T00:00:00Z").toLocaleDateString("en-US", {
  month: "short", day: "numeric", year: "numeric", timeZone: "UTC"
});
const label = text => text.replaceAll("_"," ").replace(/\b[a-z]/g, c => c.toUpperCase());
const sources = {dolly:"Dolly",oasst1:"OpenAssistant",simplewiki:"Simple Wiki",emails:"Emails",daily:"Daily"};
const sourceName = key => sources[key] || label(key);
function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden","true");
  use.setAttribute("href", "assets/icons.svg#" + name);
  svg.append(use);
  return svg;
}
function link(url, name, className) {
  const a = element("a", className, name);
  a.href = url;
  return a;
}
function themeButton() {
  const dark = document.documentElement.dataset.theme === "dark";
  $(".theme").setAttribute("aria-label", `Switch to ` + (dark ? "light" : "dark") + " mode");
}
themeButton();
$(".theme").onclick = () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  try {localStorage.setItem("theme", root.dataset.theme)} catch {}
  themeButton();
};
async function fetchJSON(file, signal) {
  const response = await fetch("data/" + file, {signal});
  if (!response.ok) throw new Error(response.status);
  return response.json();
}
function showError(file, retry) {
  const box = $("#error");
  const button = element("button", "", "Try again");
  button.onclick = retry;
  box.replaceChildren("Couldn’t load " + file + ". ", button);
  if (location.protocol === "file:") box.append(" Open the site over HTTP using the README instructions.");
  box.hidden = false;
}
function paginate(items, page, size, render) {
  const max = Math.ceil(items.length / size);
  const start = (page-1)*size;
  $("#empty").hidden = items.length > 0;
  $(".pagination").hidden = !items.length;
  $("#range").textContent = `Showing ` + number(start+1) + "–" + number(Math.min(start+size, items.length)) + " of " + number(items.length);
  const pages = $("#pages");
  pages.replaceChildren();
  function add(n, symbol, name) {
    const b = element("button");
    b.append(symbol ? icon(symbol) : String(n));
    b.setAttribute("aria-label",name || "Page " + n);
    if (n===page) b.setAttribute("aria-current","page");
    b.disabled = n < 1 || n > max;
    b.onclick = () => {
      render(n);
      $("#heading").focus({preventScroll:true});
      $("#heading").scrollIntoView({block:"start"});
    };
    pages.append(b);
  }
  add(page-1,"prev","Previous page");
  const first = Math.max(1,Math.min(page-2, max-4));
  for (let n=first; n<=Math.min(max,first+4); n++) add(n);
  add(page+1,"next","Next page");
  return items.slice(start,start+size);
}
function overview(data) {
  const unique = [...new Set(data.shards.map(entry => entry.source))];
  $("#total").textContent = number(data.total);
  $("#shards").textContent = number(data.shards.length);
  $("#sources").textContent = number(unique.length);
  $("#updated").textContent = date(data.updated);
  const search = $("#search"), source = $("#source");
  unique.forEach(key => source.add(new Option(sourceName(key),key)));
  function render(page=1) {
    const query = search.value.trim().toLowerCase();
    const filtered = data.shards.filter(row =>
      (!source.value || source.value === row.source) &&
      (row.file+" "+sourceName(row.source)).toLowerCase().includes(query));
    const tbody = $("#rows");
    tbody.replaceChildren();
    for (const item of paginate(filtered,page,10,render)) {
      const row = tbody.insertRow();
      const url = "browse.html?shard=" + item.file;
      const filename = link(url,item.file,"filename");
      filename.prepend(icon("file"));
      row.insertCell().append(filename);
      row.insertCell().append(element("span","tag "+item.source,sourceName(item.source)));
      row.insertCell().textContent = number(item.count);
      row.insertCell().textContent = date(item.added);
      const buttons = element("div","row-actions");
      const browse = link(url, "Browse");
      browse.setAttribute("aria-label","Browse " + item.file);
      browse.append(icon("right"));
      const download = link("data/" + item.file,"","icon-button");
      download.download = item.file;
      download.title = "Download " + item.file;
      download.setAttribute("aria-label",download.title);
      download.append(icon("down"));
      buttons.append(browse,download);
      row.insertCell().append(buttons);
    }
  }
  search.oninput = source.onchange = () => render();
  $("#empty button").onclick = () => { search.value = source.value = ""; render() };
  render();
}
function lesson(row, source) {
  const article = row.type === "text";
  const node = element("details");
  const summary = element("summary");
  const meta = element("span","meta");
  meta.append(element("span","kind " + row.type,label(row.type)),element("span","",label(row.topic)),element("code","",row.id));
  summary.append(meta,element("span","summary", article ? row.title : row.task),icon("chevron"));
  const body = element("div","body");
  if (!article) body.append(element("strong","","Answer"));
  body.append(element("p","",article ? row.text : row.answer));
  const tools = element("div","tools");
  const copy = element("button","","Copy JSON");
  copy.prepend(icon("copy"));
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(row,null,2));
      copy.textContent = "Copied";
    } catch {
      const area = element("textarea");
      area.value = JSON.stringify(row,null,2);
      area.readOnly = true;
      body.append(area);
      area.select();
      copy.textContent = "Select and copy below";
      return;
    }
    setTimeout(() => copy.replaceChildren(icon("copy"),"Copy JSON"),1500);
  };
  tools.append(copy);
  if (source === "simplewiki") {
    const url = "https://simple.wikipedia.org/wiki/" + encodeURIComponent(row.title.replaceAll(" ","_"));
    const original = link(url,"Original article");
    original.append(icon("upRight"));
    tools.append(original);
  }
  body.append(tools);
  node.append(summary,body);
  return node;
}
function browser({shards}) {
  const dropdown = $("#shard"), search = $("#search"), type = $("#type"), topic = $("#topic");
  const controls = [search,type,topic];
  const url = new URL(location.href);
  const requested = url.searchParams.get("shard");
  let current = Math.max(0,shards.findIndex(e => e.file === requested));
  let records = [], controller;
  for (const entry of shards) dropdown.add(new Option(entry.file,entry.file));
  for (const t of ["task","text"]) type.add(new Option(label(t),t));
  function render(page=1) {
    const query = search.value.trim().toLowerCase();
    const results = records.filter(row =>
      (!type.value || row.type===type.value) && (!topic.value || row.topic===topic.value) &&
      (!query || Object.values(row).some(value => value.toLowerCase().includes(query))));
    $("#heading").textContent = number(results.length) + (results.length===1 ? " lesson" : " lessons");
    $("#reset").hidden = !controls.some(input => input.value);
    const items = paginate(results,page,15,render);
    $("#lessons").replaceChildren(...items.map(row=>lesson(row,shards[current].source)));
  }
  async function load(index) {
    if (index < 0 || index >= shards.length) return;
    controller?.abort();
    controller = new AbortController();
    const {signal} = controller;
    records = [];
    current = index;
    const {file,count} = shards[current];
    dropdown.value = file;
    url.searchParams.set("shard",file);
    history.replaceState(null,"",url);
    $("#prev").disabled = index===0;
    $("#next").disabled = index===shards.length-1;
    $("#download").href = "data/" + file;
    $("#download").download = file;
    $("#lessons").replaceChildren();
    $("#heading").textContent = "Loading lessons…";
    $("#error").hidden = $("#reset").hidden = $("#empty").hidden = $(".pagination").hidden = true;
    controls.forEach(control => {control.value = ""; control.disabled = true});
    topic.options.length = 1;
    try {
      const data = await fetchJSON(file,signal);
      if (signal.aborted) return;
      if (!Array.isArray(data.lessons) || data.lessons.length!==count) throw new Error("Invalid shard");
      records = data.lessons;
      [...new Set(records.map(row=>row.topic))].sort().forEach(key=>topic.add(new Option(label(key),key)));
      controls.forEach(control => control.disabled = false);
      render();
    } catch {
      if (signal.aborted) return;
      $("#heading").textContent = "Shard unavailable";
      showError(file,() => load(index));
    }
  }
  dropdown.onchange = () => load(dropdown.selectedIndex);
  $("#prev").onclick = () => load(current-1);
  $("#next").onclick = () => load(current+1);
  search.oninput = type.onchange = topic.onchange = () => render();
  $("#empty button").onclick = $("#reset").onclick = () => {
    controls.forEach(control=>control.value = "");
    render();
  };
  load(current);
}
async function start() {
  const page = document.body.dataset.page;
  if (page === "licenses") return;
  try {
    const data = await fetchJSON("index.json");
    if (page === "index") overview(data);
    else browser(data);
  } catch {
    showError("index.json",() => location.reload());
  }
}
start();
