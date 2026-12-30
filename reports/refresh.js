// The marker contains a single CSS property. A copied HTML file works without it.
(() => {
 const id="BUILD_ID";
 const tag=document.createElement("span");
 tag.textContent=" · "+id;
 tag.title="Content revision";
 document.querySelector("header small").append(tag);
 if(location.protocol!=="file:")return;
 const saved=history.state?.wavepipe;
 if(saved && saved.url===location.href) {
   history.replaceState(null,"");
   restoreView(saved.view);
   requestAnimationFrame(()=>scrollTo(saved.x,saved.y));
 }
 let checking=false;
 function check(){
   if(checking||document.hidden||document.querySelector("input:active,select:active"))return;
   checking=true;
   const marker=document.createElement("link");
   marker.rel="stylesheet";
   marker.href=location.pathname+".revision.css?"+Date.now();
   marker.onload=()=>{
     const next=getComputedStyle(document.documentElement).getPropertyValue("--wavepipe-revision").trim();
     marker.remove();
     checking=false;
     if(!/^r[0-9a-f]{12}$/.test(next)||next==="r"+id)return;
     history.replaceState({wavepipe:{url:location.href,x:scrollX,y:scrollY,view:saveView()}},"");
     location.reload();
   };
   marker.onerror=()=>{marker.remove();clearInterval(timer)};
   document.head.append(marker);
 }
 const timer=setInterval(check,20000);
 document.addEventListener("visibilitychange",check);
})();
