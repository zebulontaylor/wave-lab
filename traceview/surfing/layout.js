// The masks never move. Only the measured probe states change on each frame.
board = (() => {
  let layout,cells;
  const layers={
    nwell:"#6f8170",pdiff:"#ff957f",ndiff:"#85d9ad",psd:"#e0a482",nsd:"#7cb18d",
    poly:"#f7cb77",ndc:"#a5b7dc",pdc:"#ddb7b7",pc:"#deac7a",psc:"#eabeb0",nsc:"#68c8e2",
    li:"#99bacc",mcon:"#d7e5f2",m1:"#82acda",v1:"#f6b9c7",m2:"#bd9afd",v2:"#e5d7f9",
    m3:"#5fcbea",v3:"#fff9ea",m4:"#f8c977"
  };
  const zoom=$("mapZoom"), probe=$("mapCell"), jump=$("mapTarget"), slider=$("mapSlider");
  const colors=["#006a65","#6b3fac","#a44500"];
  let frame, scale, ctx, height;
  function stop(){
    cancelAnimationFrame(frame);
    frame=null;
    $("mapPlay").textContent="Play";
  }
  function resize(){
    if(!trace.activity) return;
    const scroll=$("mapScroll");
    scroll.style.maxHeight=zoom.value==="1"?"none":"58vh";
    const fit=Math.max(400,innerHeight*.6)*layout.width/layout.height;
    const width=zoom.value==="1"?Math.min(scroll.clientWidth,fit):scroll.clientWidth*(+zoom.value);
    scale=width/layout.width;
    height=layout.height*scale;
    $("map").style.width=width+"px";
    $("map").style.height=height+"px";
    function context(id){
      const canvas=$(id), dpi=Math.min(window.devicePixelRatio,4608/width);
      canvas.width=Math.round(width*dpi);
      canvas.height=Math.round(height*dpi);
      const c=canvas.getContext("2d");
      c.scale(dpi,dpi);
      return c;
    }
    const masks=context("masks"), mode=$("mapLayers").value;
    masks.translate(0,height-170*scale);
    masks.scale(scale,-scale);
    for (const [name,color] of Object.entries(layers)){
      const rects=layout.layers[name];
      if(!rects || (mode==="metal" && !/^[mv][234]$/.test(name)) ||
          (mode==="device" && /^(m|v|li)/.test(name))) continue;
      masks.fillStyle=color;
      masks.globalAlpha=mode==="all" ? (name==="m4" || name==="m3" ? .64 : .30) : .72;
      for(let i=0;i<rects.length;i+=4){
        const x=rects[i], y=rects[i+1];
        masks.fillRect(x,y,rects[i+2]-x,rects[i+3]-y);
      }
    }
    ctx=context("overlay");
  }
  const top=y=>height-(y+170)*scale;
  function select(){
    stop();
    $("physical").hidden=!trace.activity;
    if (!trace.activity) return;
    const {links}=trace.summary;
    const geometry=traces[0].layouts[links];
    if(layout!==geometry){
      layout=geometry;
      cells=Object.entries(layout.cells);
      probe.replaceChildren(...cells.map(([name,c])=>new Option(name+" · "+c.kind,name)));
      probe.value="s1";
    }
    $("mapLaunch").replaceChildren(...trace.words.map((w,i)=>new Option("#"+i,i)));
    const operations=["launch","low sum and carry",...Array(links).fill("relay"),"high XOR and carry","final sum"];
    const targets=[["overlap","Stage overlap"],["clock","Clock rise"],
      ...operations.map((s,k)=>[k,"Tap "+k+" · "+s]),["q","Read Q"],["time","Cursor"]];
    if(trace.summary.peak_inflight>1) targets.unshift(["flight","Two words in flight"]);
    jump.replaceChildren(...targets.map(([id,s])=>new Option(s,id)));
    jump.lastElementChild.disabled=true;
    $("mapCaption").textContent=pretty(layout.width/1000)+" × "+pretty(layout.height/1000)+" µm   ·   "+
      pretty(layout.area)+" µm²   ·   "+cells.length+" cells   ·   Distributed RC extraction. The cursor follows half-supply crossings.";
    $("mapRuns").replaceChildren();
    for (const run of traces.filter(t=>t.activity && t.summary.links===links)){
      const s=run.summary, row=$("mapRuns").insertRow();
      row.classList.toggle("selected",run===trace);
      const values=[s.corner.toUpperCase()+" · "+run.vdd+" V · "+run.temperature+" °C",pretty(s.period_ps),
        pretty(1e6/s.period_ps),pretty(s.min_stage_overlap_ps,3),
        s.q_window_ps.map(v=>pretty(v)).join(" – "),pretty(s.energy_pj,3)];
      for(const v of values) row.insertCell().textContent=v;
    }
    $("hash").append(document.createElement("br"),"Drawing SHA-256  "+layout.hash);
    resize();
  }
  function launch(){
    stop();
    $("mapLaunch").value=index;
    slider.min=windowStart;
    slider.max=windowEnd;
    const older=Math.min(index,trace.words.length-2);
    const a=trace.words[older], b=trace.words[older+1];
    const lo=Math.max(a.valid,b.stage[0]), hi=Math.min(a.end,b.stage[1]);
    jump.querySelector('[value="overlap"]').disabled=hi<=lo;
    $("mapOverlap").textContent="The three result bits of #"+older+" and four stage 1 bits of #"+(older+1)+
      (hi>lo?" overlap for "+ps(hi-lo)+", from "+ps(lo)+" to "+ps(hi)+".":" have no common high interval.")+
      (b.ready<a.first?" All inputs of #"+(older+1)+" arrive "+ps(a.first-b.ready)+" before the first result bit of #"+older+".":
        " The older result has started before the next input word is complete.");
    let t;
    if(jump.value==="time") jump.value=hi>lo?"overlap":"0";
    if (jump.value==="flight") t=overlapTime();
    else if (jump.value==="q") t=word.read;
    else if(jump.value==="clock") t=trace.root[index][0];
    else if(jump.value==="overlap" && lo<hi) t=(lo+hi)/2;
    else {
      if (jump.value==="overlap" || !jump.value) jump.value="0";
      const pulse=trace.spines[0][+jump.value][index];
      t=(pulse[0]+pulse[1])/2;
    }
    observe(t);
  }
  function show(t){
    slider.value=t;
    $("mapTime").textContent=ps(t);
    const seen=new Map([[index,colors[0]]]);
    let marked;
    ctx.clearRect(0,0,layout.width*scale,height);
    ctx.textAlign="center";
    ctx.textBaseline="middle";
    const h=layout.pitch*scale;
    for(const [name,c] of cells){
      const x=c.x*scale, y=top(c.y+layout.pitch), w=c.width*scale;
      const events=trace.activity[name], rx=c.kind==="surf_rx", selected=probe.value===name;
      const i=rx?-1:events.findIndex(([a,b])=>a<=t && t<b);
      const state=rx?events.filter(a=>a<=t).length%2:null;
      const high=i>=0;
      const pin=high?events[i][2]:c.pins[0];
      if (high && !seen.has(i)) seen.set(i,colors[seen.size] || colors[2]);
      const color=seen.get(i);
      if(high){
        ctx.fillStyle=color;
        ctx.globalAlpha=.87;
        ctx.fillRect(x,y,w,h);
        ctx.globalAlpha=1;
      }
      ctx.lineWidth=selected?2.5:1;
      ctx.strokeStyle=selected?"#ffdf65":high?"#d0fff5":"#93a9b8";
      ctx.strokeRect(x+1,y+1,w-2,h-2);
      const suffix=c.pins.length===2?" · "+Number(c.pins[0]===pin):"";
      const tag=rx?"Q "+state:high?"#"+i+suffix:"";
      const size=Math.min(15,Math.max(11,w/8));
      ctx.font="600 "+size+"px system-ui";
      const title=w>ctx.measureText(name).width+6?name:"";
      const message=tag && w>ctx.measureText(tag).width+4?tag:"";
      const labels=h>2*(size+5)?[title,message].filter(Boolean):[message||title].filter(Boolean);
      labels.forEach((s,k)=>{
        const cy=y+h/2+(k-(labels.length-1)/2)*(size+5);
        const width=ctx.measureText(s).width;
        if(!high){
          ctx.fillStyle="rgba(9,27,43,.86)";
          ctx.fillRect(x+(w-width)/2-3,cy-size/2-2,width+6,size+4);
        }
        ctx.fillStyle=rx?"#ffecad":"white";
        ctx.fillText(s,x+w/2,cy);
      });
      if(selected){
        const note=rx?"Q = "+state:high?"#"+i+" · "+pin+(c.low?" low":" high")+" from "+ps(events[i][0])+" to "+ps(events[i][1]):
          "No pulse now. #"+index+" on "+events[index][2]+" runs from "+ps(events[index][0])+" to "+ps(events[index][1]);
        marked=rx||high?pin:events[index][2];
        const [u,v]=layout.labels[marked];
        $("mapProbe").textContent=note+"   ·   Probe ("+pretty(u/1000,3)+", "+pretty(v/1000,3)+") µm";
      }
    }
    const path=layout.routes[marked];
    $("mapRoute").disabled=!path;
    if(path && $("mapRoute").checked){
      ctx.beginPath();
      for (const leg of path){
        ctx.moveTo(leg[0]*scale,top(leg[1]));
        for (let i=2;i<leg.length;i+=2) ctx.lineTo(leg[i]*scale,top(leg[i+1]));
      }
      ctx.strokeStyle="#14283b";ctx.lineWidth=4;ctx.stroke();
      ctx.strokeStyle="#ffdf65";ctx.lineWidth=2;ctx.stroke();
    }
    const [u,v]=layout.labels[marked];
    ctx.beginPath(); ctx.arc(u*scale,top(v),4,0,2*Math.PI);
    ctx.fillStyle="#ffdf65";ctx.fill();
    ctx.strokeStyle="#14283b";ctx.lineWidth=1.6;ctx.stroke();
    $("mapOutput").replaceChildren();
    for (const [id,color] of seen){
      const w=trace.words[id], x=w.operands[0], tag=document.createElement("strong");
      tag.style.color=color;
      tag.textContent=(id===index?"Selected ":"Active ")+"#"+id+" · "+(x&3)+" + "+(x>>2)+" = "+w.results[0];
      $("mapOutput").append(tag);
    }
  }
  $("mapLaunch").onchange=e=>selectLaunch(+e.target.value);
  jump.onchange=launch;
  function manual(){stop();jump.value="time"}
  slider.oninput=()=>{manual();observe(+slider.value)};
  function centerProbe(){
    const c=layout.cells[probe.value], viewport=$("mapScroll");
    viewport.scrollLeft=(c.x+c.width/2)*scale-viewport.clientWidth/2;
    viewport.scrollTop=top(c.y+layout.pitch/2)-viewport.clientHeight/2;
    show(+slider.value);
  }
  probe.onchange=centerProbe;
  $("mapRoute").onchange=()=>show(+slider.value);
  $("overlay").onclick=e=>{
    const rect=e.currentTarget.getBoundingClientRect();
    const x=(e.clientX-rect.left)/scale, y=(height-e.clientY+rect.top)/scale-170;
    const hit=cells.find(([,c])=>c.x<=x && x<c.x+c.width && c.y<=y && y<c.y+layout.pitch);
    if(hit){probe.value=hit[0];show(+slider.value)}
  };
  $("mapLayers").onchange=()=>{resize();show(+slider.value)};
  zoom.onchange=()=>{resize();centerProbe()};
  $("mapPlay").onclick=()=>{
    if(frame!=null){stop();$("mapPlay").textContent="Resume";return}
    const from=trace.root[index][0], to=word.read;
    const initial=+$("cursor").value;
    const resume=$("mapPlay").textContent==="Resume" && initial<to?initial:from;
    const begin=performance.now();
    function tick(now){
      const t=resume+(now-begin)*(to-from)/6500;
      observe(Math.min(to,t));
      if(t<to) frame=requestAnimationFrame(tick);
      else stop();
    }
    $("mapPlay").textContent="Pause";
    jump.value="time";
    frame=requestAnimationFrame(tick);
  };
  return {select,launch,resize,show,manual};
})();
