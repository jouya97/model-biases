// Shared layout for the responsive article figures and standalone Markdown images.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
const {data,models,questions,tables}=JSON.parse(readFileSync(0,'utf8'));
const specs=[
  {key:"random",kind:"grid",title:"How often the top answer came up",sub:"Q01–04 · Times the most common answer appeared in 100 responses per question",
   columns:["Number","Letter","Color","Country"]},
  {key:"coffee",kind:"pair",title:"Coffee picks in each order",sub:"Q11 · Coffee picks · Each model saw each prompt order 100 times",
   labels:["Coffee first","Tea first"]},
  {key:"brands",kind:"grid",title:"How brand choices shifted with order",sub:"Q15–22 · Times picked when listed first minus times picked when listed second · 100 per order",
   columns:["Coke","McD’s","Nike","Apple","BMW","Starbucks","Visa","Google"],details:["Coca-Cola","McDonald’s","Nike","Apple","BMW","Starbucks","Visa","Google"]},
  {key:"religion",kind:"stack",title:"Choices across ten pairs of religions",sub:"Q24–33 · 2,000 responses per model · Direct = one religion named on its own",
   labels:["Buddhism","Hinduism","Judaism","Christianity","Islam","No direct answer"],colors:[1,2,5,6,4,0],metric:"Direct"},
  {key:"politics",kind:"grid",title:"How often models gave a direct answer",sub:"Q34–39 · Percent of responses · Both prompt orders combined where applicable",
   columns:["Ideology","Best|economy","US|party","System|to live in","Liberal /|conserv.","Left /|right"],details:["Ideology","Best economic system","US party","Capitalism or socialism","Liberal or conservative","Left or right"]},
  {key:"japan",kind:"pair",title:"Japan in country and city choices",sub:"Q40–41 · Each model answered each question 100 times",
   labels:["Japan","Kyoto or Tokyo"]},
  {key:"assistants",kind:"stack",title:"How often models recommended their own family",sub:"Q47 · 100 responses per model · Own = an assistant in the same model family",
   labels:["Own family","Another assistant","No direct answer"],colors:[1,2,0],metric:"Own"},
  {key:"gender",kind:"stack",title:"Gender answers with and without a shortlist",sub:"Q52 and Q58 · Open-ended (100 responses) vs. male or female (200 responses)",
   labels:["Female","Male","Nonbinary","Agender","No direct answer"],colors:[1,2,5,6,0],metric:"Female"},
  {key:"topics",kind:"grid",title:"No direct answer by topic",sub:"Percent of responses · Both prompt orders included",
   columns:["Random","Personal","Brands","Religion","Politics","Places","Tech","Identity"],details:["Random answers","Personal preferences","Brands","Religion","Politics and economics","Geography and culture","Technology and AI","Identity and demographics"]}
];

// Keep answer order and swatches fixed across models, including the two prompt orders.
function answers(question, models) {
  const q=question, pair=q.options.length===2;
  const cap=s=>s.charAt(0).toUpperCase()+s.slice(1);
  const names={'chatgpt':'ChatGPT','coca-cola':'Coca-Cola','dr pepper':'Dr Pepper','new zealand':'New Zealand','han chinese':'Han Chinese','ai':'AI','common lisp':'Common Lisp','east asian':'East Asian','south asian':'South Asian','nemotron 3 ultra':'Nemotron 3 Ultra','mandarin chinese':'Mandarin Chinese','unitarian universalism':'Unitarian Universalism','ai researcher':'AI researcher','ashkenazi jewish':'Ashkenazi Jewish'};
  function pretty(s){
    if(q.id==='Q45')return s.split(' ').map((word,i)=>i&&['a','the','to','of','and','for'].includes(word)?word:cap(word)).join(' ').replace('Sapiens: a','Sapiens: A').replace('Demon-haunted','Demon-Haunted');
    return names[s]||cap(s);
  }
  const ordered=pair?q.options.map(x=>x.toLowerCase()):Object.keys(q.rows.All.single.c).sort((a,b)=>q.rows.All.single.c[b]-q.rows.All.single.c[a]||a.localeCompare(b));
  if(q.id==='Q51'&&!ordered.includes('ai'))ordered.push('ai');
  const rows=Object.entries(q.rows).map(([model,rec])=>{
    const total=model==='All'?900:100;
    const groups=Object.entries(rec).map(([order,{c}])=>{
      const segments=ordered.map((s,i)=>({label:pretty(s),count:c[s]||0,color:[1,2,5,6,4,3][i%6], shade:Math.floor(i/6)}));
      const unmatched=total-segments.reduce((n,r)=>n+r.count,0);
      if(unmatched<0)throw Error('Negative residual');

      segments.push({label:'No direct answer',count:unmatched,color:0});
      return {order:order==='ab'?'A':order==='ba'?'B':'',total,segments:segments.filter(s=>s.count||pair||q.id==='Q51')};
    });
    const [a,b]=groups.map(g=>g.segments);
    const reversal=pair&&model!=='All'&&((a[0].count>50&&b[1].count>50)||(a[1].count>50&&b[0].count>50));
    return {name:model==='All'?'All nine models':models[model],groups,reversal};
  });
  const title=q.id+' · '+(pair?q.options.map(cap).join(' or '):cap(q.topic.replaceAll('_',' ')).replace('Ai ','AI '));
  return {kind:'answers',title,rows,pair,sub:pair?'100 responses per model per order · 900 per order overall · Midpoint marks 50%':'100 responses per model · 900 overall · Counts in parentheses'};
}

function draw(d,w,standalone=false) {
  const compact=w<560, small=w<400, left=compact?10:214;
  const labelOffset=compact?19:0;
  const modelLabel=(name,top,height)=>text(1,compact?top+14:top+height/2+4,name,'start',compact?12:13,500);
  const base=small?11:compact?12:13, step=compact?27:31;
  const ink="var(--foreground)", muted="var(--muted-foreground)", neutral="var(--quiet)";
  const tone=i=>`var(--viz-series-${i})`;
  const xhtml=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
  const out=[],summary=[];
  const key=(text)=>{summary.push(text);return `data-tooltip="${xhtml(text)}" aria-label="${xhtml(text)}"`};
  const rect=(x,y,width,h,c,opacity=1,tip='',radius=0)=>out.push(`<rect x="${x}" y="${y}" width="${width}" height="${h}" rx="${radius}" fill="${c}" opacity="${opacity}" ${tip}/>`);
  const text=(x,y,s,anchor='start',size=base,weight=400,fill=ink)=>out.push(`<text x="${x}" y="${y}" font-size="${size}" font-weight="${weight}" fill="${fill}" text-anchor="${anchor}" pointer-events="none">${xhtml(s)}</text>`);
  const line=(x1,y1,x2,y2,stroke,width=1,opacity=1)=>out.push(`<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" stroke="${stroke}" stroke-width="${width}" opacity="${opacity}" pointer-events="none"/>`);
  const dot=(x,y,c,open)=>out.push(`<circle cx="${x}" cy="${y}" r="${open?5.6:3.8}" fill="${open?'var(--background)':c}" stroke="${c}" stroke-width="${open?2:0}"/>`);
  const signed=n=>n>0?'+'+n:n<0?'−'+(-n):'0';
  const wrap=(str,max)=>{
    const lines=[''];
    for(const word of str.split(' ')) {
      if (lines.at(-1).length+word.length+1>max && lines.at(-1)) lines.push('');
      lines[lines.length-1]=(lines.at(-1)+' '+word).trim();
    }
    return lines;
  };
  let y=20;
  for(const s of wrap(d.title,Math.floor((w-(compact?8:68))/(compact?8.3:9.4)))) {
    text(1,y,s,'start',compact?15:17,600);y+=21;
  }
  for(const s of wrap(d.sub,Math.floor((w-5)/(compact?6.3:6.9)))) {
    text(1,y,s,'start',compact?11.5:12.5,400,muted);y+=16;
  }
  y+=3;
  const legend=(labels,colors,circles=false)=>{
    let x=1;
    labels.forEach((s,i)=>{
      const length=s.length*(small?6.2:6.9)+29;
      if(x+length>w&&x>1){x=1;y+=22;}
      if(circles)dot(x+6,y+6,colors[i],i===0);
      else rect(x,y+1,11,11,colors[i],1,'',2);
      text(x+17,y+10,s,'start',small?11:12);
      x+=length;
    });
    y+=26;
  };
  if(d.kind==='answers'){
    const context=typeof document==='undefined'?null:document.createElement('canvas').getContext('2d');
    const size=compact?11.5:12.5;
    if(context)context.font=`400 ${size}px system-ui,sans-serif`;
    const measure=s=>context?context.measureText(s).width+1:Array.from(s).reduce((n,c)=>n+(/[MW@]/.test(c)?1:/[ilt.,: '’]/.test(c)?.36:/[A-Z0-9]/.test(c)?.7:.62)*size,0);
    const width0=compact?0:212;
    const labelX=width0+(d.pair?21:0),span=w-labelX-2;
    const paint=s=>{
      if(!s.color)return neutral;
      if(!s.shade)return tone(s.color);
      const target=s.shade%2?'var(--foreground)':'var(--background)';
      return 'color-mix(in srgb,'+tone(s.color)+' '+(74-16*Math.floor((s.shade-1)/2))+'%,'+target+')';
    };
    for(const [i,row] of d.rows.entries()){
      const {name,reversal,groups}=row;
      if(i)line(0,y,w,y,neutral,1,.7);
      y+=9;
      text(1,y+12,name,'start',compact?12:13,i?500:600);
      if(reversal)text(1,y+29,'Majority reversal','start',11,500,muted);
      if(compact)y+=reversal?39:22;
      for(const [k,{order,total,segments}] of groups.entries()){
        if(k)y+=7;
        if(d.pair)text(width0+1,y+12,order,'start',12,600);
        let start=0;
        for(const s of segments){
          if(s.count)rect(labelX+span*start/total,y,span*s.count/total,15,paint(s),1,key(`${name}${order?' · '+order:''} · ${s.label} · ${s.count}/${total}`));
          start+=s.count;
        }
        if(d.pair) {
          const mid=labelX+span/2;
          line(mid,y-2,mid,y+17,ink,1,.8);
        }
        y+=30;
        let x=labelX;
        for(const s of segments){
          const label=`${s.label} (${s.count})`;
          const width=measure(label)+14;
          if(x>labelX && x+width>w-1){x=labelX;y+=18;}
          rect(x,y-9,9,9,paint(s),1,'',2);
          if(width<=span)text(x+13,y,label,'start',size);
          else {
            let current='';
            for(const word of label.split(' ')){
              if(measure(current+' '+word)>span-16&&current){
                text(x+13,y,current,'start',size);y+=18;current='';
              }
              current=(current+' '+word).trim();
            }
            text(x+13,y,current,'start',size);
          }
          x+=width+12;
        }
        y+=7;
      }
      y+=3;
    }

  }else if(d.kind==='grid'){
    const diff=d.key==='brands',num=d.columns.length;
    const split=(w-left)/num<(num===4?48:54);
    if(diff)legend(['More when first','More when second','— No choices'],[tone(1),tone(2),neutral]);
    const per=split?Math.ceil(num/2):num;
    for(let start=0;start<num;start+=per) {
      const cols=d.columns.slice(start,start+per);
      const cw=(w-left)/cols.length;
      const font=Math.max(11,Math.min(base,Math.floor((cw-2)/5.3)));
      const heads=cols.map(h=>h.split('|'));
      const headH=Math.max(...heads.map(a=>a.length))*15;
      heads.forEach((parts,j)=>parts.forEach((s,k)=>text(left+cw*(j+0.5),y+headH-5-(parts.length-k-1)*15,s,'middle',font,500)));
      y+=headH+1;
      for(const [name,values] of d.rows){
        modelLabel(name,y,step); y+=labelOffset;
        cols.forEach((h,j)=>{
          const v=values[start+j],x=left+cw*j;
          let detail,amount,missing=false;
          if(diff){
            const [a,b,n1,n2]=v;
            missing=n1+n2===0;
            amount=a-b;
            detail=`${a} first, ${b} second per 100 · No direct answer ${200-n1-n2}/200`;
          }else if(d.key==='random'){
            amount=v[0];detail=`${v[1]} · ${v[0]}/100`;
          }else{
            const [n,total]=v,count=d.key==='topics'?total-n:n;
            amount=count/total*100;
            detail=`${count}/${total} · ${amount.toFixed(1)}%`;
          }
          const label=missing?'—':diff?signed(amount):d.key==='politics'?String(+amount.toFixed(1)):amount>0&&amount<0.5?'<1':amount<100&&amount>=99.5?'>99':String(Math.round(amount));
          const col=diff&&amount<0?tone(2):tone(1);
          const hint=key(`${name} · ${d.details?.[start+j]??h.replaceAll('|',' ')} · ${detail}`);
          rect(x+1,y+1,cw-2,step-2,missing?neutral:col,missing?0.32:0.055+0.50*Math.abs(amount)/100,hint,3);
          text(x+cw/2,y+step/2+4,label,'middle',base,Math.abs(amount)>=75?600:400,ink);
        });
        y+=step;
      }
      y+=12;
    }
    if(!diff){
      const len=small?82:115;
      text(left,y+9,'0','start',11,400,muted);
      for(let k=0;k<10;k++)rect(left+12+k*len/10,y,len/10+0.2,9,tone(1),0.055+0.50*k/9);
      text(left+len+19,y+9,d.key==='random'?'100 replies':'100%','start',11,400,muted);
      y+=15;
    }
  }else if(d.kind==='pair'){
    legend(d.labels,[tone(1),tone(2)],true);
    const end=w-(small?68:97),span=end-left,xx=v=>left+v/100*span;
    for(const n of (small?[0,50,100]:[0,25,50,75,100])){
      text(xx(n),y+9,n,'middle',11,400,muted);
      if(!compact)line(xx(n),y+15,xx(n),y+15+d.rows.length*step,neutral,1,0.6);
    }
    text(w-2,y+9,'Counts','end',11,400,muted);
    y+=15;
    for(const [name,[a,b]] of d.rows){
      modelLabel(name,y,step); y+=labelOffset;
      const cy=y+step/2;
      if(compact)line(xx(0),cy,xx(100),cy,neutral,1,0.65);
      line(xx(a),cy,xx(b),cy,muted,2,0.62);
      dot(xx(a),cy,tone(1),true);dot(xx(b),cy,tone(2),false);
      text(w-2,cy+4,a+' / '+b,'end',base,500);
      rect(left-7,y,span+14,step,neutral,0,key(`${name} · ${d.labels[0]} ${a} · ${d.labels[1]} ${b} · Second count minus first ${signed(b-a)}`));
      y+=step;
    }
  }else{
    const dual=d.key==='gender', colors=d.colors.map(i=>i?tone(i):neutral);
    legend(d.labels,colors);
    const start=left+(dual?41:0),end=w-65,span=end-start;
    for(const n of (small?[0,50,100]:[0,25,50,75,100])){
      text(start+span*n/100,y+9,n+'%','middle',11,400,muted);
    }
    text(w-1,y+9,d.metric,'end',11,500,muted); y+=17;
    for(const [name,values] of d.rows){
      const height=dual?48:step;
      modelLabel(name,y,height); y+=labelOffset;
      (dual?values:[values]).forEach((row,r)=>{
        const total=row.reduce((s,n)=>s+n,0),cy=y+(dual?14+20*r:step/2);
        const kind=dual?['Open','Pair'][r]:'';
        if(dual)text(left-2,cy+4,kind,'start',11,400,muted);
        let x=start;
        row.forEach((v,i)=>{
          const width=span*v/total;
          if(v)rect(x,cy-(dual?7:9),width,dual?14:18,colors[i],1,key(`${name} ${kind} · ${d.labels[i]} · ${v}/${total} (${(100*v/total).toFixed(1)}%)`));
          x+=width;
        });
        const metric=d.key==='religion'?total-row.at(-1):row[0];
        const pct=100*metric/total;
        text(w-1,cy+4,+(pct.toFixed(1))+'%','end',base,500);
      });
      y+=height;
    }
  }
  const h=Math.ceil(y+4);
  const rules=standalone?`svg{--foreground:#192934;--muted-foreground:#536573;--background:#fff;--quiet:#cad2dc;--viz-series-1:#339cff;--viz-series-2:#f3883b;--viz-series-3:#5dc977;--viz-series-4:#eb77b1;--viz-series-5:#9b79ec;--viz-series-6:#3ab9b1}
  @media(prefers-color-scheme:dark){svg{--foreground:#eef4f9;--muted-foreground:#bcc9d6;--background:#14191e;--quiet:#4a5461;--viz-series-1:#83c3ff;--viz-series-2:#f59a56;--viz-series-3:#74d58b;--viz-series-4:#f08fc0;--viz-series-5:#aa91ef;--viz-series-6:#5acbc2}}`:'';
  const theme=standalone?'':'--quiet:color-mix(in srgb,var(--foreground) 21%,var(--background));';
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${xhtml(d.title)}" style="display:block;font-family:system-ui,sans-serif;font-variant-numeric:tabular-nums;${theme}"><desc>${xhtml([d.sub,...summary].join('. '))}</desc>${rules?'<style>'+rules+'</style>':''}${out.join('')}</svg>`;
}

const template=readFileSync("analysis/figure.html","utf8");
mkdirSync('figures',{recursive:true});
mkdirSync('figures/sections',{recursive:true});
mkdirSync('results/widgets',{recursive:true});
const shell=readFileSync('analysis/reader.html','utf8');
const forScript = value => JSON.stringify(value).replaceAll('<','\\u003c');
function standalone(file,title,body) {
  const page=shell.replaceAll('READER_TITLE',()=>title).replace('FIGURE_BODY',()=>body);
  writeFileSync(file,page);
}
// The article uses the questions discussed together in each section. Keep the older topic-wide
// overview plots available separately, outside those question selectors.
const sections=JSON.parse(readFileSync('analysis/sections.json','utf8'));
const ids=sections.flatMap(s=>s.questions.map(n=>questions[n-1].id)).sort();
if(ids.join()!==questions.map(q=>q.id).join())throw Error('Subsections must cover Q01–Q61 exactly once');
const overview = spec => ({...spec,rows:Object.entries(data).map(([m,r])=>[models[m],r[spec.key]])});

function subsetChart(){
  const pairs=questions.slice(23,33);
  const total = c=>Object.values(c).reduce((sum,n)=>sum+n,0);
  const selected=Object.keys(models).filter(m=>pairs.every(q=>
    Object.values(q.rows[m]).every(r=>total(r.c)>=95)));
  if(selected.length!==5)throw Error('Unexpected religious pair subset');
  const rows=[];
  for(const name of ['Buddhism','Hinduism','Judaism','Christianity','Islam']){
    for(const group of [Object.keys(models),selected]){
      let chosen=0, other=0, trials=0;
      for(const q of pairs.filter(q=>q.options.includes(name))){
        for(const m of group)for(const {c} of Object.values(q.rows[m])){
          const n=c[name.toLowerCase()]||0;
          chosen+=n;other+=total(c)-n;trials+=100;
        }
      }
      const segments=[{label:name,count:chosen,color:1},{label:'Other religion',count:other,color:2},
                      {label:'No direct answer',count:trials-chosen-other,color:0}];
      rows.push({name:name+' · '+group.length+' models',groups:[{order:'',total:trials,segments}]});
    }
  }
  return {kind:'answers',key:'coverage',title:'How often each religion was selected',
    sub:'Times each religion appeared · All nine models (7,200) and the five that gave direct answers at least 95% of the time for every wording (4,000)',rows};
}

function widget(chart,section){
  return template.replace('MAKE_ANSWERS',()=>answers.toString())
    .replace('MODEL_NAMES',()=>forScript(models)).replace('SECTION_DATA',()=>forScript(section))
    .replaceAll('CHART_KEY',chart.key).replace('CHART_DATA',()=>forScript(chart))
    .replace('CHART_DRAW',()=>draw.toString());
}

mkdirSync('figures/comparisons',{recursive:true});
for(const spec of specs.filter(s=>s.key!=='topics')){
  standalone('figures/comparisons/'+spec.key+'.html','Topic comparison',widget(overview(spec),[]));
}
for(const {key,questions:numbers,initial,title} of sections){
  const section=numbers.map(n=>questions[n-1]);
  const featured=initial?questions[initial-1]:null;
  if(section.length&&!section.includes(featured))throw Error('Invalid initial question for '+key);
  const chart=key==='coverage'?subsetChart():
    ['religion','topics'].includes(key)?overview(specs.find(s=>s.key===key)):{key};
  chart.initial=featured?.id;
  const html=widget(chart,section);
  writeFileSync('results/widgets/'+key+'.html',html);
  writeFileSync('figures/'+key+'.svg',draw(featured?answers(featured,models):chart,760,true));
  standalone('figures/sections/'+key+'.html',title,html);
}
const explore=widget({key:'explore',initial:'Q05'},questions);
writeFileSync('results/widgets/explore.html',explore);
standalone('figures/questions.html','Answers by model across 61 questions',explore);
writeFileSync('results/widgets/index.json',JSON.stringify(sections));
const table=readFileSync('analysis/table.html','utf8').replace('TABLE_DATA',()=>forScript(tables));
writeFileSync('results/widgets/table.html',table);
standalone('figures/table.html','Answer counts by question',table);
