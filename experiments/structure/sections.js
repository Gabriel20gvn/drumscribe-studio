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
  function barBoundaries({bpm, offset=0, measures, measureBpms}) {
    if (!Number.isFinite(bpm) || bpm <= 0 || !Number.isFinite(offset) || offset < 0 ||
        !Number.isSafeInteger(measures) || measures < 1 || measures > 10000)
      throw new Error("Tempo ou quantidade de compassos inválidos");
    if (measureBpms === undefined) return Array.from({length:measures+1},(_,i)=>offset+i*(240/bpm));
    if (!Array.isArray(measureBpms) || measureBpms.length!==measures ||
        measureBpms.some(v=>!Number.isFinite(v)||v<=0)) throw Error("Mapa de andamento inválido");
    const starts=[offset];
    for(const v of measureBpms) {
      const end=starts[starts.length-1]+240/v;
      if(!Number.isFinite(end)||end<=starts[starts.length-1]) throw Error("Mapa de andamento inválido");
      starts.push(end);
    }
    return starts;
  }
  function barAtTime(starts, seconds) {
    let lo=0, hi=starts.length-1;
    while(lo+1<hi){const mid=(lo+hi)>>1;if(starts[mid]<=seconds)lo=mid;else hi=mid;}
    return lo;
  }
  function mapSegments(segments, timing) {
    const starts=barBoundaries(timing);
    const measures=timing.measures;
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
    let first = 0;
    return Array.from({length:measures},(_,i)=>{
      const start = starts[i], end = starts[i+1];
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
  const defaults=()=>Object.fromEntries(Object.entries(TYPES).map(([key,[,color]])=>[key,color]));
  function validatePalette(input) {
    if (!input || typeof input!=="object" || Array.isArray(input)) throw Error("Paleta inválida");
    const result=defaults();
    for(const key of Object.keys(result)){
      if(!Object.hasOwn(input,key)||typeof input[key]!=="string"||!/^#[0-9a-f]{6}$/i.test(input[key])) throw Error("Cor inválida");
      result[key]=input[key].toLowerCase();
    }
    return result;
  }
  function validateRecord(data, fingerprint, timing) {
    if (!data||data.version!==2||!/^([a-f0-9]{64})$/.test(fingerprint)||data.fingerprint!==fingerprint)
      throw Error("Marcações pertencem a outra partitura ou formato incompatível");
    if (!data.timing||data.timing.bpm!==timing.bpm||data.timing.offset!==timing.offset||
      data.timing.measures!==timing.measures||!Array.isArray(data.bars)||data.bars.length!==timing.measures)
      throw Error("Tempos ou compassos incompatíveis");
    const savedStarts=barBoundaries(data.timing), currentStarts=barBoundaries(timing);
    if(savedStarts.some((v,i)=>Math.abs(v-currentStarts[i])>1e-9)) throw Error("Mapa de andamento incompatível");
    if(typeof data.enabled!=="boolean")throw Error("Preferência de cores inválida");
    const bars=data.bars.map((b,i)=>{
      if(!b||b.measure!==i+1||!Object.hasOwn(TYPES,b.label)||!["suggestion","manual","unclassified"].includes(b.source)||
        !(b.segmentId===null||(Number.isSafeInteger(b.segmentId)&&b.segmentId>0)))throw Error("Marcação inválida");
      return {measure:i+1,label:b.label,source:b.source,segmentId:b.segmentId};
    });
    return {version:2,fingerprint,timing:{...timing},bars,palette:validatePalette(data.palette),enabled:data.enabled};
  }
  function annotateGrid(render, bars, enabled=true, palette=defaults()) {
    if (!render || !Array.isArray(render.cards) || render.cards.length !== bars.length)
      throw new Error("Quantidade de compassos incompatível");
    render.cards.forEach(({card},i)=>{
      card.querySelector(".structure-label")?.remove();
      card.style.removeProperty("--section-color");
      card.classList.toggle("section-colored",!!enabled);
      if (!enabled) return;
      const bar=bars[i], key=label(bar.label), [name]=TYPES[key], color=palette[key];
      card.style.setProperty("--section-color",color);
      const tag=document.createElement("span");
      tag.className="structure-label";
      tag.textContent=name+(bar.source==="manual"?" · manual":"");
      card.querySelector(".drum-grid-heading")?.append(tag);
    });
  }
  const api={TYPES,barBoundaries,barAtTime,mapSegments,editRange,annotateGrid,defaults,validatePalette,validateRecord};
  if (typeof module!=="undefined" && module.exports) module.exports=api;
  else root.DrumSections=api;
})(typeof globalThis!=="undefined"?globalThis:this);
