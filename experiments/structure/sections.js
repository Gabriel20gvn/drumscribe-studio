/* Pure section metadata logic. No modification to notes, score timing or library. */
(function(root) {
  "use strict";
  const TYPES = Object.freeze({
    intro: ["Introdução", "#2563eb"], verse: ["Verso", "#15803d"],
    prechorus: ["Pré-refrão", "#0e7490"], chorus: ["Refrão", "#b45309"],
    bridge: ["Ponte", "#7e22ce"], instrumental: ["Instrumental", "#c2410c"],
    solo: ["Solo", "#c2410c"], outro: ["Finalização", "#b91c1c"],
    break: ["Pausa", "#475569"], unknown: ["Sem classificação", "#64748b"]
  });
  function label(value) {
    const key = String(value || "").toLowerCase().replace(/[\s_-]/g, "");
    return Object.prototype.hasOwnProperty.call(TYPES, key) ? key : "unknown";
  }
  function mapSegments(segments, {bpm, offset=0, measures}) {
    if (!Number.isFinite(bpm) || bpm <= 0 || !Number.isFinite(offset) || offset < 0 ||
        !Number.isSafeInteger(measures) || measures < 1 || measures > 10000)
      throw new Error("Tempo ou quantidade de compassos inválidos");
    if (!Array.isArray(segments) || segments.length > 10000)
      throw new Error("Seções inválidas");
    let previousEnd = 0;
    const cleaned = segments.map((s,i) => {
      if (!s || !Number.isFinite(s.start) || !Number.isFinite(s.end) ||
          s.start < previousEnd-0.000001 || s.start < 0 || s.end <= s.start)
        throw new Error("Seções devem estar em ordem, sem sobreposição");
      previousEnd = s.end;
      return {start:s.start,end:s.end,label:label(s.label),segmentId:i+1};
    });
    const seconds = 240/bpm;
    let first = 0;
    return Array.from({length:measures},(_,i)=>{
      const start = offset+i*seconds, end = start+seconds;
      while (first<cleaned.length && cleaned[first].end<=start) first++;
      let best = null, overlap = 0;
      for (let j=first;j<cleaned.length && cleaned[j].start<end;j++) {
        const s=cleaned[j], amount=Math.min(end,s.end)-Math.max(start,s.start);
        if (amount>overlap+1e-9) {best=s;overlap=amount;}
      }
      return {measure:i+1,label:best?.label || "unknown",segmentId:best?.segmentId || null,
        source:best?"suggestion":"unclassified"};
    });
  }
  function editRange(bars, from, to, type) {
    if (!Number.isSafeInteger(from) || !Number.isSafeInteger(to) ||
        from<1 || to<from || to>bars.length || !Object.prototype.hasOwnProperty.call(TYPES,type))
      throw new Error("Intervalo ou seção inválidos");
    return bars.map((bar,i)=>i+1>=from && i+1<=to?
      {...bar,label:type,source:"manual",segmentId:null}: {...bar});
  }
  function annotateGrid(render, bars, enabled=true) {
    if (!render || !Array.isArray(render.cards) || render.cards.length !== bars.length)
      throw new Error("Quantidade de compassos incompatível");
    render.cards.forEach(({card},i)=>{
      card.querySelector(".structure-label")?.remove();
      card.style.removeProperty("--section-color");
      card.classList.toggle("section-colored",!!enabled);
      if (!enabled) return;
      const bar=bars[i], [name,color]=TYPES[label(bar.label)];
      card.style.setProperty("--section-color",color);
      const tag=document.createElement("span");
      tag.className="structure-label";
      tag.textContent=name+(bar.source==="manual"?" · manual":"");
      card.querySelector(".drum-grid-heading")?.append(tag);
    });
  }
  const api={TYPES,mapSegments,editRange,annotateGrid};
  if (typeof module!=="undefined" && module.exports) module.exports=api;
  else root.DrumSections=api;
})(typeof globalThis!=="undefined"?globalThis:this);
