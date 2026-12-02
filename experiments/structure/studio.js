/* Optional authenticated local generator. Existing preview remains usable without it. */
(async()=>{
 "use strict";
 let resultId=null,busy=false,poll=null,maxBytes=0;
 const panel=$("studio-panel"),status=$("studio-status");
 try{const r=await (await privateFetch("/api/studio")).json();if(!r.experimental||!Number.isSafeInteger(r.max_bytes)||r.max_bytes<=0)return;maxBytes=r.max_bytes;panel.hidden=false;$("nav-generate").hidden=false}catch(e){return}
 function display(s){
  busy=s.status==="running";$("studio-generate").disabled=busy;
  if(busy){status.textContent=s.phase||"Processando";$("studio-open").disabled=true;}
  else if(s.status==="completed"){
   resultId=s.id;$("studio-open").disabled=false;
   status.textContent=s.sections==="suggested"?"Partitura pronta · sugestões salvas na biblioteca experimental.":"Partitura pronta · classifique as seções manualmente.";
  }else if(s.status==="failed"){status.textContent=s.detail||"Falha no processamento";$("studio-open").disabled=true;}
 }
 async function check(){
  try{const s=await (await privateFetch("/api/studio/status")).json();display(s);
   if(busy)poll=setTimeout(check,1500);
  }catch(e){status.textContent=e.message+" · consulte novamente a biblioteca.";busy=false;$("studio-generate").disabled=false;}
 }
 $("studio-generate").onclick=async()=>{
  if(busy)return;
  const file=$("studio-file").files[0];
  if(!file||file.size>maxBytes){status.textContent="Escolha um WAV de até "+Math.floor(maxBytes/1024/1024)+" MiB.";return}
  busy=true;$("studio-generate").disabled=true;$("studio-open").disabled=true;clearTimeout(poll);
  status.textContent="Enviando áudio...";
  try{
   const s=await (await privateFetch("/api/studio/generate?title="+encodeURIComponent($("studio-title").value),{
    method:"POST",headers:{"Content-Type":"audio/wav"},body:file
   })).json();display(s);await check();
  }catch(e){busy=false;$("studio-generate").disabled=false;status.textContent=e.message;}
 };
 $("studio-open").onclick=async()=>{
  if(!resultId)return;
  await $("library-connect").onclick();
  if(!catalog.has(resultId)){status.textContent="Resultado ainda indisponível.";return}
  $("library-item").value=resultId;await $("library-open").onclick();
  if(remote?.id===resultId)status.textContent="Resultado aberto. Revise as seções e salve suas correções no servidor.";
 };
 function mediaPath(name){return "/api/studio/media/"+encodeURIComponent(remote.id)+"/"+name}
 $("studio-audio").onclick=()=>{
  if(!remote)return;
  if(audioUrl){URL.revokeObjectURL(audioUrl);audioUrl=null}
  audio.src=mediaPath($("studio-track").value);audio.load();activeBar=-1;
 };
 // The original library-open action is shared by generated and previously saved scores.
 const open=$("library-open").onclick;
 $("library-open").onclick=async()=>{
  await open();
  $("studio-media").hidden=!remote;
  if(remote){$("studio-midi").href=mediaPath("partitura_bateria.mid");$("studio-zip").href=mediaPath("audio_kit_bateria.zip")}
 };
 // Clear stale links when another local score is loaded.
 setInterval(()=>{if(!remote)$("studio-media").hidden=true},500);
 await check();
})();
