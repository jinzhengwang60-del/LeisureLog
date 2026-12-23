// The on-screen badge and the downloadable print use the same local drawing primitives.
const palettes = {
  sticker: ["#fff9e9","#413451","#ef675d","#ffcc68","#b8e3d8","#8478c9"],
  minimal: ["#fafaf8","#1c2b53","#3154d0","#adcbff","#e3ecff","#5976d9"],
  sunny: ["#f6fcff","#1b3659","#ed784c","#ffdf89","#a8dcef","#437ead"],
  editorial: ["#f5efdf","#24241f","#b83d22","#e99666","#e7dbc4","#666757"],
  arcade: ["#fff1e8","#1d2b53","#ff004d","#ffec27","#29adff","#7e5aaa"],
  terminal: ["#e4e4e4","#101832","#123f99","#ffe977","#78c4cc","#5b68c3"],
};
export const skinName = () => document.documentElement.dataset.style || "sticker";

function drawScene(ctx, style, kind) {
  const [paper, ink, accent, gold, light, mid] = palettes[style] || palettes.sticker;
  const night = kind === "night", pixel = ["arcade","terminal"].includes(style);
  ctx.lineCap = ctx.lineJoin = "round";
  function paint(fill, line, width=3) {
    if (fill) {ctx.fillStyle=fill;ctx.fill();}
    if (line) {ctx.lineWidth=width;ctx.strokeStyle=line;ctx.stroke();}
  }
  function box(x,y,w,h,fill,r=0,line=null,width=3) {
    ctx.beginPath();ctx.roundRect(x,y,w,h,r);paint(fill,line,width);
  }
  function oval(x,y,w,h,fill,line=null,width=3) {
    ctx.beginPath();ctx.ellipse(x,y,w,h,0,0,Math.PI*2);paint(fill,line,width);
  }
  function path(s,fill,line=null,width=3) {
    const p=new Path2D(s);
    if(fill){ctx.fillStyle=fill;ctx.fill(p);}
    if(line){ctx.strokeStyle=line;ctx.lineWidth=width;ctx.stroke(p);}
  }
  function star(x,y,r,color) {
    ctx.save();ctx.translate(x,y);ctx.scale(r/10,r/10);
    path("M0 -11Q1 -1 10 0Q1 1 0 11Q-1 1 -10 0Q-1 -1 0 -11Z",color);ctx.restore();
  }
  const sky = night ? ink : light;
  if(style==="terminal") {
    box(18,8,264,164,paper,0,ink);
    box(23,13,254,19,accent);box(255,16,16,12,paper);
    path("M259 18L267 26M267 18L259 26",null,ink,2);
    box(23,36,254,130,sky);box(29,17,13,10,gold);
    box(49,20,62,4,paper);
  } else if(style==="sunny") {
    const g=ctx.createLinearGradient(0,10,0,161);
    g.addColorStop(0,night?"#1f265b":"#71b9ef");g.addColorStop(1,night?"#905e91":"#fff3c2");
    box(17,11,266,151,g,18,paper,6);
    path("M20 130Q70 66 178 132Q230 77 281 122V146H20Z",mid);
    path("M20 137Q79 98 170 142Q240 119 281 131V156H20Z",night?ink:"#579f97");
    path("M86 14V156M217 14V156M20 64H280",null,paper,5);
  } else if(style==="arcade") {
    box(14,11,272,158,night?"#392755":ink,4,ink,4);
    for(let i=0;i<10;i++) box(21+i*27,148-(i%3)*10,23,10+(i%3)*10,mid);
    for(let i=0;i<3;i++) {
      ctx.save();ctx.translate(30+i*20,25);
      path("M0 3H4V0H8V3H10V0H14V3H17V8H14V11H11V14H6V11H3V8H0Z",accent);
      ctx.restore();
    }
  } else if(style==="editorial") {
    oval(150,88,113,76,sky,ink,1.5);
    ctx.save();ctx.clip();
    for(let i=-140;i<305;i+=5) path("M"+i+" 175l155 -171",null,night?mid:paper,1.6);
    ctx.restore();oval(150,88,119,81,null,ink,1);
  } else if(style==="minimal") {
    oval(151,90,80,80,sky);
    oval(151,90,112,65,null,mid,1);
    oval(43,107,4,4,accent); oval(251,61,3,3,ink);
  } else {
    ctx.save();ctx.translate(150,89);ctx.rotate(-0.075);
    box(-112,-62,224,127,sky,24,"#fff",9);
    for(let i=-95;i<110;i+=14) for(let j=-52;j<62;j+=14)
      oval(i,j,1,1,night?"#76648a":"#87c7bf");
    ctx.restore();
    ctx.save();ctx.translate(84,25);ctx.rotate(-.22);
    box(-30,-8,60,16,"#ffda80db");
    for(let i=-25;i<26;i+=10) path("M"+i+" -6l-6 12",null,"#ffffff95",4);
    ctx.restore();
  }
  if(night){
    path("M225 38A21 21 0 1 0 246 65A23 23 0 0 1 225 38Z",gold);
  } else if(kind==="morning"||style==="sunny"){
    oval(225,49,14,14,gold);
    for(let i=0;i<8;i++){ctx.save();ctx.translate(225,49);ctx.rotate(i*Math.PI/4);box(19,-1.5,6,3,gold);ctx.restore();}
  }
  for(const [x,y,r] of [[69,68,10],[92,47,5],[239,95,9],[214,78,5],[48,102,4],[190,29,5]])
    star(x,y,r,pixel||night?gold:accent);
  // A small travelling cat. Its equipment reflects this month's activity.
  oval(149,157,87,8,"#10133628");
  path("M190 143Q232 153 223 123C219 109 240 104 239 127Q242 159 194 157Z",paper,ink,4);
  path("M99 149Q97 99 117 94H173Q197 103 199 152Q160 163 99 149Z",mid,ink,4);
  const head="M92 74L95 35Q96 29 102 32L127 47Q150 41 170 47L193 31Q199 28 200 35L204 76C213 119 179 122 148 122C106 122 80 113 92 74Z";
  if(style==="sticker") path(head,null,"#fff",12);
  path(head,paper,ink,4);
  path("M102 45L116 53L101 61ZM193 44L180 53L194 60Z",accent);
  path("M135 47L140 60M149 46V56M162 47L158 59",null,mid,4);
  oval(113,94,8,4,"#f69683");oval(184,94,8,4,"#f69683");
  for(const x of [126,171]){
    oval(x,81,4.5,6.5,ink);oval(x+1,79,1.3,1.6,paper);
    if(["study","return"].includes(kind)) oval(x,82,17,14,null,ink,3);
  }
  if(["study","return"].includes(kind)) path("M143 82H154",null,ink,2);
  path("M145 90L152 90L148 94Z",ink,ink,1);
  path("M140 95Q144 100 148 94Q153 100 157 95M99 93L80 88M99 99L81 102M197 93L216 88M197 99L215 102",null,ink,2);
  path("M105 113Q149 129 191 113L193 125L201 147L180 141L176 129Q140 138 104 124Z",accent,ink,3);
  if(kind==="player"){
    box(106,124,84,33,ink,13);box(123,130,5,19,paper);box(116,137,19,5,paper);
    oval(169,138,4,4,gold);oval(179,144,4,4,accent);
    path("M91 75C82 6 219 6 205 75",null,ink,7);
    for(const x of [83,199]) box(x,65,14,30,accent,6,ink,3);
  } else if(kind==="explore"||kind==="return"){
    oval(149,139,23,23,gold,ink);oval(149,139,17,17,paper,ink,2);
    path("M157 126L153 143L142 152L145 136Z",accent,ink,2);
  } else if(kind==="study"||kind==="log"){
    path("M110 122Q134 122 149 133Q162 122 188 122V153Q162 151 149 161Q133 151 110 153Z",gold,ink);
    path("M149 133V159M119 133L137 137M160 138L178 133",null,ink,2);
  } else {
    box(103,118,91,42,night?mid:gold,6,ink);
    box(98,156,101,6,paper,3,ink,2);star(148,138,11,night?paper:ink);
    if(kind==="create")path("M195 137L216 97L224 102L202 142L194 147Z",gold,ink,3);
  }
  for(const x of [105,192])oval(x,145,10,8,paper,ink,3);
  if(style==="arcade")for(let y=13;y<168;y+=4)box(17,y,266,1,"#10133626");
}

export function drawBadge(canvas, style, kind) {
  const c = canvas.getContext("2d");
  c.clearRect(0,0,canvas.width,canvas.height);
  const pixel = style==="arcade" || style==="terminal";
  const layer = document.createElement("canvas");
  layer.width = pixel ? 150 : 900; layer.height = pixel ? 90 : 540;
  const ctx = layer.getContext("2d");
  ctx.scale(layer.width/300,layer.height/180);
  drawScene(ctx,style,kind);
  c.imageSmoothingEnabled=!pixel;
  c.drawImage(layer,0,0,canvas.width,canvas.height);
}

export function printCard(style, data, title, description) {
  const [paper,ink,accent,,light,mid] = palettes[style] || palettes.sticker;
  const canvas=document.createElement("canvas");
  canvas.width=1440; canvas.height=840;
  const c=canvas.getContext("2d");
  c.fillStyle=paper;c.fillRect(0,0,1440,840);
  c.fillStyle=accent;c.fillRect(0,0,1440,15);
  const text=(value,x,y,size,color,bold=400)=>{
    c.font=bold+" "+size+'px "Microsoft YaHei", sans-serif'; c.fillStyle=color;c.fillText(value,x,y,1270);
  };
  text("LeisureLog",82,112,48,ink,700);
  text("月度画像    /    "+data.month.replace("-"," · "),973,108,30,ink);
  text(title,80,328,85,ink,700);
  const pic=document.createElement("canvas");pic.width=900;pic.height=540;
  drawBadge(pic,style,data.portrait.kind);
  c.imageSmoothingEnabled=style!=="arcade" && style!=="terminal";
  c.drawImage(pic,725,150,645,387);
  let line="",y=415;
  c.font='34px "Microsoft YaHei", sans-serif';
  const width=s=>c.measureText(s).width;
  // Balance short captions and keep punctuation and time units with their numbers.
  const target=width(description)/Math.ceil(width(description)/620);
  for(const word of description.match(/[0-9]+ *(?:天|小时|分钟|点|个)?[，。]?|.[，。]?/gu)){
    if(line && (width(line+word)>635 || (width(line)>=target-17 && width(line+word)>target+12))){
      text(line.trim(),84,y,34,ink);line="";y+=56;
    }
    line+=word;
  }
  if(line.trim())text(line.trim(),84,y,34,ink);
  const max=Math.max(1,...data.days.map(d=>d.seconds));
  const w=1274/data.days.length;
  data.days.forEach((day,i)=>{
    const height=Math.max(5,day.seconds/max*95);
    c.fillStyle=day.seconds ? (i<10?mid:i<20?ink:accent) : light;
    c.fillRect(84+i*w,681-height,w-8,height);
  });
  text("有记录的 "+data.recorded_days+" 天",84,757,28,ink);
  text("截至 "+data.end.replaceAll("-","."),1076,757,28,ink);
  return canvas;
}
