/* AlphaTab overlay only. Coordinates are taken from the same bounds used by the original cursor. */
(function(root){
"use strict";
function paint(container,api,marks,enabled,palette=root.DrumSections.defaults()){
  container.querySelectorAll(".section-overlay").forEach(n=>n.remove());
  if(!enabled||!api?.boundsLookup||api.score?.masterBars?.length!==marks.length)return 0;
  const surface=container.querySelector(".at-surface");
  if(!surface)return 0;
  const layer=document.createElement("div");
  layer.className="section-overlay";
  layer.setAttribute("aria-hidden","true");
  Object.assign(layer.style,{position:"absolute",inset:"0",pointerEvents:"none",zIndex:"1"});
  let count=0;
  marks.forEach((bar,i)=>{
    const bound=api.boundsLookup.findMasterBarByIndex(i);
    const b=bound?.lineAlignedBounds||bound?.visualBounds;
    if(!b||![b.x,b.y,b.w,b.h].every(Number.isFinite)||b.w<=0||b.h<=0)return;
    const key=Object.hasOwn(root.DrumSections.TYPES,bar.label)?bar.label:'unknown';
    const [name]=root.DrumSections.TYPES[key],color=palette[key];
    const el=document.createElement("div");
    el.className="staff-section";
    el.dataset.measure=String(i+1);
    el.dataset.section=bar.label;
    Object.assign(el.style,{position:"absolute",left:(surface.offsetLeft+b.x)+"px",top:(surface.offsetTop+b.y)+"px",
      width:b.w+"px",height:b.h+"px",background:color+"14",borderTop:"3px solid "+color,boxSizing:"border-box"});
    if(i===0||marks[i-1].label!==bar.label||marks[i-1].segmentId!==bar.segmentId){
      const tag=document.createElement("span");
      tag.className="staff-section-name";
      tag.textContent=name;
      Object.assign(tag.style,{position:"absolute",top:"0",left:"2px",fontSize:"10px",fontWeight:"bold",
        color:color,background:"#fff",maxWidth:"100%",overflow:"hidden",whiteSpace:"nowrap"});
      el.append(tag);
    }
    layer.append(el);count++;
  });
  container.append(layer);
  return count;
}
function positionCursor(container,api,index){
  const cursor=container.querySelector(".preview-cursor");
  const surface=container.querySelector(".at-surface");
  const b=api?.boundsLookup?.findMasterBarByIndex(index);
  const line=b?.lineAlignedBounds||b?.visualBounds;
  if(!cursor||!surface||!line)return;
  Object.assign(cursor.style,{left:(surface.offsetLeft+line.x)+"px",top:(surface.offsetTop+line.y)+"px",
    width:line.w+"px",height:line.h+"px"});
  cursor.hidden=false;
}
root.StaffSections={paint,positionCursor};
})(globalThis);
