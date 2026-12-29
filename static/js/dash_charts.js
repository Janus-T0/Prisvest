/* ---- sankey: dynamic actual / annual budget money flow ---- */
(function(){
  const el=document.getElementById('sankey');
  if(!el) return;
  const tt=document.getElementById('sankeyTt');
  const card=document.getElementById('sankeyCard');
  const hintEl=document.getElementById('sankeyHint');
  const snEl=document.getElementById('sankeyNote');
  const tabsEl=document.getElementById('sankeyTabs');
  const ca=DATA.cashflow_actual;
  const hasActual=Boolean(ca && ca.income_total>0 && ca.months>0);
  if(tabsEl && !hasActual) tabsEl.hidden=true;
  let mode=hasActual?'actual':'budget';

  const short=n=>n.replace('通勤交通','交通').replace('水电燃气','水电').replace('宠物/娱乐/其他','宠物/娱乐');

  function renderSankey(m){
    mode=m;
    if(tt) tt.classList.remove('on');
    if(tabsEl) tabsEl.querySelectorAll('button').forEach(b=>b.classList.toggle('on', b.dataset.m===mode));

    let rootVal=0, income=0, spend=0, save=0, big=[], dest=[], cols=[], flowSpecs=[];
    let grossSpend=0, netSpend=0, reimb=0, repayOff=0, offsetAll=0, invBuy=0, invSell=0, invNet=0, baseEq=0, baseBond=0;

    if(mode==='actual' && hasActual){
      income=ca.income_total||0;
      reimb=ca.reimbursement_total||0;
      repayOff=ca.repay_offset_total||0;
      offsetAll=reimb+repayOff;
      const catEntries=Object.entries(ca.categories||{})
        .map(([k,v])=>({name:short(k),value:+v||0}))
        .filter(x=>x.value>0)
        .sort((a,b)=>b.value-a.value);
      grossSpend=catEntries.reduce((s,x)=>s+x.value,0) || ca.gross_expense_total || ca.expense_total || 0;
      netSpend=Math.max(0, grossSpend-offsetAll);
      save=Math.max(0, income-netSpend);
      const deficit=Math.max(0, netSpend-income);
      invBuy=ca.inv_buy_total||0;
      invSell=ca.inv_sell_total||0;
      invNet=ca.inv_net_total!=null?ca.inv_net_total:(invBuy-invSell);

      const threshold=grossSpend*0.05;
      const small=[];
      catEntries.forEach(e=>{ (e.value<threshold?small:big).push(e); });
      if(small.length){
        const sName=small.length<=3?small.map(x=>x.name).join('/'):small.slice(0,2).map(x=>x.name).join('/')+`等${small.length}项`;
        big.push({name:sName,value:small.reduce((s,x)=>s+x.value,0),detail:small.map(x=>`${x.name} ${_f0(x.value)}`).join(' / ')});
      }

      const offLabel = (reimb>0 && repayOff>0) ? '报销与回款' : (repayOff>0 ? '代付回款' : '差旅报销');
      const offDetail = (reimb>0 && repayOff>0)
        ? `差旅报销 ${_f0(reimb)} + 代付回款 ${_f0(repayOff)}，与账面垫付对冲`
        : (repayOff>0 ? '个人代付/AA 回款，与账面支出对冲' : '公司报销入账，与账面差旅垫付对冲');
      if(deficit===0){
        const reimbShown=Math.min(offsetAll, grossSpend);
        rootVal=income+reimbShown;
        const col0=reimbShown>0?[
          {name:offLabel,value:reimbShown,color:'var(--ink3)',detail:offDetail},
          {name:'个人收入',value:income,color:'var(--ink2)',detail:`工资奖金 ${_f0((ca.salary_income_total||0)-(ca.reimb_allowance_total||0))}${ca.reimb_allowance_total>0?` + 通讯补贴 ${_f0(ca.reimb_allowance_total)}`:''} + 其他收入 ${_f0(ca.other_income_total||0)}`}
        ]:[
          {name:`近 ${ca.months} 月收入`,value:income,color:'var(--ink2)'}
        ];
        const spendLabel=reimbShown>0?'账面支出':'消费';
        const col1=[{
          name:spendLabel,value:grossSpend,color:'var(--sk-consume)',
          subText:reimbShown>0?`${_f0(grossSpend)} · 个人净 ${_f0(netSpend)}`:null,
          pctBase:income
        }];
        if(save>0) col1.push({name:'净结余',value:save,color:'var(--s1)',pctBase:income});
        if(save>0){
          const invPos=Math.max(0, invNet);
          const invShown=Math.min(invPos, save);
          const cashLeft=Math.max(0, save-invShown);
          if(invShown>0){
            const invDetail=invPos>save
              ? `基金/债券买入 ${_f0(invBuy)} − 卖出 ${_f0(invSell)} = 净买入 ${_f0(invPos)}（其中动用前期留存 ${_f0(invPos-save)}）`
              : `基金/债券买入 ${_f0(invBuy)} − 卖出 ${_f0(invSell)}`;
            dest.push({name:'投资净买入',value:invShown,color:'var(--s1)',detail:invDetail,pctBase:save});
          }
          if(cashLeft>0){
            dest.push({name:invShown>0?'现金留存':'储蓄留存',value:cashLeft,color:'var(--ink3)',pctBase:save});
          }
        }
        cols=[
          col0,
          col1,
          big.map(n=>({...n,color:'var(--sk-consume)',pctBase:grossSpend})).concat(dest)
        ];
        if(reimbShown>0){
          flowSpecs.push({src:cols[0][0],tgt:cols[1][0],value:reimbShown,color:'var(--ink3)',parent:offLabel,parentVal:reimbShown,flowTitle:`${offLabel} → 账面支出（对冲）`});
          if(netSpend>0) flowSpecs.push({src:cols[0][1],tgt:cols[1][0],value:netSpend,color:'var(--sk-consume)',parent:'个人收入',parentVal:income,flowTitle:'个人收入 → 个人净消费'});
          if(save>0) flowSpecs.push({src:cols[0][1],tgt:cols[1][1],value:save,color:'var(--s1)',parent:'个人收入',parentVal:income});
        }else{
          if(netSpend>0) flowSpecs.push({src:cols[0][0],tgt:cols[1][0],value:netSpend,color:'var(--sk-consume)',parent:'收入',parentVal:income});
          if(save>0) flowSpecs.push({src:cols[0][0],tgt:cols[1][1],value:save,color:'var(--s1)',parent:'收入',parentVal:income});
        }
        big.forEach((n,i)=>flowSpecs.push({src:cols[1][0],tgt:cols[2][i],value:n.value,color:'var(--sk-consume)',parent:spendLabel,parentVal:grossSpend}));
        if(save>0) dest.forEach((n,i)=>flowSpecs.push({src:cols[1][1],tgt:cols[2][big.length+i],value:n.value,color:n.color,parent:'净结余',parentVal:save}));
      }else{
        rootVal=grossSpend;
        const spendLabel=offsetAll>0?'账面支出':'消费';
        const col0=[];
        if(offsetAll>0) col0.push({name:offLabel,value:offsetAll,color:'var(--ink3)',detail:offDetail});
        if(income>0) col0.push({name:'个人收入',value:income,color:'var(--ink2)'});
        col0.push({name:'动用存量',value:deficit,color:'var(--sk-consume)'});
        cols=[
          col0,
          [{name:spendLabel,value:grossSpend,color:'var(--sk-consume)',subText:offsetAll>0?`${_f0(grossSpend)} · 个人净 ${_f0(netSpend)}`:null,pctBase:grossSpend}],
          big.map(n=>({...n,color:'var(--sk-consume)',pctBase:grossSpend}))
        ];
        cols[0].forEach(n=>flowSpecs.push({src:n,tgt:cols[1][0],value:n.value,color:n.color,parent:n.name,parentVal:n.value}));
        big.forEach((n,i)=>flowSpecs.push({src:cols[1][0],tgt:cols[2][i],value:n.value,color:'var(--sk-consume)',parent:spendLabel,parentVal:grossSpend}));
      }
    }else{
      const budgetExps=(DATA.expenses||[])
        .map(e=>({name:short(e.name),value:+e.value||0}))
        .filter(x=>x.value>0)
        .sort((a,b)=>b.value-a.value);
      spend=budgetExps.reduce((s,x)=>s+x.value,0) || cf.spend || 0;
      income=cf.income||0;
      save=Math.max(0, income-spend);
      const deficit=Math.max(0, spend-income);
      const threshold=spend*0.05;
      const small=[];
      budgetExps.forEach(e=>{ (e.value<threshold?small:big).push(e); });
      if(small.length){
        const sName=small.length<=3?small.map(x=>x.name).join('/'):small.slice(0,2).map(x=>x.name).join('/')+`等${small.length}项`;
        big.push({name:sName,value:small.reduce((s,x)=>s+x.value,0),detail:small.map(x=>`${x.name} ${_f0(x.value)}`).join(' / ')});
      }
      const monthly=RULES.monthly||{};
      baseEq=monthly.base_equity!=null?monthly.base_equity:0;
      baseBond=monthly.bond||0;
      const dcaItems=((DATA.dca&&DATA.dca.items)||[]).filter(i=>Number(i.amount)>0);
      let planItems=dcaItems.length
        ? dcaItems.map(i=>({name:`${i.name} 定投`,value:Number(i.amount)*12}))
        : [
            ...(baseEq>0?[{name:'权益定投',value:baseEq*12}]:[]),
            ...(baseBond>0?[{name:'债券定投',value:baseBond*12}]:[]),
          ];
      const inv=planItems.reduce((s,x)=>s+x.value,0);
      if(inv>save && inv>0){
        const k=save/inv;
        planItems=planItems.map(x=>({...x,value:x.value*k}));
      }
      const invUsed=planItems.reduce((s,x)=>s+x.value,0);
      const cash=Math.max(0, save-invUsed);
      if(save>0){
        planItems.forEach(x=>{ if(x.value>0) dest.push({name:x.name,value:x.value,color:'var(--s1)',pctBase:save}); });
        if(cash>0) dest.push({name:'现金留存',value:cash,color:'var(--ink3)',pctBase:save});
      }
      if(deficit===0){
        rootVal=income;
        const col1=[{name:'消费',value:spend,color:'var(--sk-consume)',pctBase:income}];
        if(save>0) col1.push({name:'储蓄',value:save,color:'var(--s1)',pctBase:income});
        cols=[
          [{name:'年收入',value:income,color:'var(--ink2)'}],
          col1,
          big.map(n=>({...n,color:'var(--sk-consume)',pctBase:spend})).concat(dest)
        ];
        if(spend>0) flowSpecs.push({src:cols[0][0],tgt:cols[1][0],value:spend,color:'var(--sk-consume)',parent:'收入',parentVal:income});
        if(save>0) flowSpecs.push({src:cols[0][0],tgt:cols[1][1],value:save,color:'var(--s1)',parent:'收入',parentVal:income});
        big.forEach((n,i)=>flowSpecs.push({src:cols[1][0],tgt:cols[2][i],value:n.value,color:'var(--sk-consume)',parent:'消费',parentVal:spend}));
        if(save>0) dest.forEach((n,i)=>flowSpecs.push({src:cols[1][1],tgt:cols[2][big.length+i],value:n.value,color:n.color,parent:'储蓄',parentVal:save}));
      }else{
        rootVal=spend;
        const col0=[];
        if(income>0) col0.push({name:'年收入',value:income,color:'var(--ink2)'});
        col0.push({name:'差额',value:deficit,color:'var(--sk-consume)'});
        cols=[
          col0,
          [{name:'消费',value:spend,color:'var(--sk-consume)',pctBase:spend}],
          big.map(n=>({...n,color:'var(--sk-consume)',pctBase:spend}))
        ];
        cols[0].forEach(n=>flowSpecs.push({src:n,tgt:cols[1][0],value:n.value,color:n.color,parent:n.name,parentVal:n.value}));
        big.forEach((n,i)=>flowSpecs.push({src:cols[1][0],tgt:cols[2][i],value:n.value,color:'var(--sk-consume)',parent:'消费',parentVal:spend}));
      }
    }

    const W=820,H=470,TOP=30,BOT=18,GAP=10,NW=16,COLX=[30,230,590];
    const maxN=Math.max(...cols.map(c=>c.length));
    const scale=(H-TOP-BOT-GAP*(maxN-1))/(rootVal||1);
    cols.forEach(col=>{
      let y=TOP;
      col.forEach(n=>{ n.x=COLX[cols.indexOf(col)]; n.y=y; n.h=n.value*scale; y+=n.h+GAP; });
    });

    const flows=[];
    const add=sp=>{
      const h=sp.value*scale;
      const f={src:sp.src,tgt:sp.tgt,value:sp.value,h,color:sp.color,parent:sp.parent,parentVal:sp.parentVal!=null?sp.parentVal:sp.src.value,flowTitle:sp.flowTitle,so:sp.src.out||0,to:sp.tgt.inn||0};
      sp.src.out=(sp.src.out||0)+h; sp.tgt.inn=(sp.tgt.inn||0)+h; flows.push(f);
    };
    flowSpecs.forEach(add);

    const parts=[`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="资金流向桑基图"><defs>`];
    flows.forEach((f,i)=>{
      parts.push(`<linearGradient id="skg${i}" x1="0%" y1="0%" x2="100%" y2="0%"><stop offset="0%" stop-color="${f.src.color}"/><stop offset="100%" stop-color="${f.tgt.color}"/></linearGradient>`);
    });
    parts.push('</defs>');
    flows.forEach((f,i)=>{
      const sx=f.src.x+NW, tx=f.tgt.x, mid=(sx+tx)/2;
      const sy0=f.src.y+f.so, sy1=sy0+f.h, ty0=f.tgt.y+f.to, ty1=ty0+f.h;
      const d=`M${sx},${sy0.toFixed(1)} C${mid},${sy0.toFixed(1)} ${mid},${ty0.toFixed(1)} ${tx},${ty0.toFixed(1)} L${tx},${ty1.toFixed(1)} C${mid},${ty1.toFixed(1)} ${mid},${sy1.toFixed(1)} ${sx},${sy1.toFixed(1)} Z`;
      parts.push(`<path d="${d}" fill="url(#skg${i})" fill-opacity=".26" stroke="var(--surface)" stroke-width="1.5" class="sk-band"/>`);
    });
    flows.forEach((f,i)=>{
      const sx=f.src.x+NW, tx=f.tgt.x, mid=(sx+tx)/2;
      const sy0=f.src.y+f.so, sy1=sy0+f.h, ty0=f.tgt.y+f.to, ty1=ty0+f.h;
      const d=`M${sx},${sy0.toFixed(1)} C${mid},${sy0.toFixed(1)} ${mid},${ty0.toFixed(1)} ${tx},${ty0.toFixed(1)} L${tx},${ty1.toFixed(1)} C${mid},${ty1.toFixed(1)} ${mid},${sy1.toFixed(1)} ${sx},${sy1.toFixed(1)} Z`;
      parts.push(`<path class="sk-hit" data-i="${i}" d="${d}" fill="transparent" stroke="transparent" stroke-width="${f.h < 14 ? 14 : 0}" style="pointer-events:all;cursor:pointer"/>`);
    });
    cols.forEach((col,ci)=>col.forEach(n=>{
      const titleTxt=n.detail?`${n.name} ${_f0(n.value)}（${n.detail}）`:`${n.name} ${_f0(n.value)}`;
      parts.push(`<rect x="${n.x}" y="${n.y.toFixed(1)}" width="${NW}" height="${Math.max(2,n.h).toFixed(1)}" rx="3" fill="${n.color}" data-tip="${esc(titleTxt)}"></rect>`);
      if(ci===0 && col.length===1){
        parts.push(`<text x="${n.x}" y="${Math.max(12,n.y-9)}" font-size="11" font-weight="600" fill="var(--ink)" style="pointer-events:none">${esc(n.name)} <tspan class="pv-svg">${_f0(n.value)}</tspan></text>`);
      }else if(ci===0){
        const y=Math.max(11,Math.min(H-4,n.y+n.h/2+4));
        parts.push(`<text x="${n.x+NW+8}" y="${y.toFixed(1)}" font-size="11" font-weight="600" fill="var(--ink)" style="paint-order:stroke;pointer-events:none" stroke="var(--surface)" stroke-width="3" stroke-linejoin="round">${esc(n.name)} <tspan class="pv-svg" fill="var(--ink2)" font-weight="400">${_f0(n.value)}</tspan></text>`);
      }else{
        const y=Math.max(11,Math.min(H-4,n.y+n.h/2+4));
        let lblBody;
        if(n.subText){
          lblBody=`${esc(n.name)} <tspan class="pv-svg" fill="var(--ink2)">${esc(n.subText)}</tspan>`;
        }else{
          const pBase=n.pctBase||rootVal;
          const pct=pBase?n.value/pBase*100:0;
          lblBody=`${esc(n.name)} <tspan class="pv-svg" fill="var(--ink2)">${_f0(n.value)} · ${pct.toFixed(1)}%</tspan>`;
        }
        parts.push(`<text x="${n.x+NW+8}" y="${y.toFixed(1)}" font-size="11" fill="var(--ink)" style="paint-order:stroke;pointer-events:none" stroke="var(--surface)" stroke-width="3" stroke-linejoin="round">${lblBody}</text>`);
      }
    }));
    parts.push('</svg>');
    el.innerHTML=parts.join('');

    const bands=el.querySelectorAll('.sk-band');
    let activeIdx=-1, leaveTimer=0;
    const resetBands=()=>{
      clearTimeout(leaveTimer); leaveTimer=0; activeIdx=-1;
      tt.classList.remove('on');
      bands.forEach(b=>{ b.style.fillOpacity='.26'; });
    };
    const scheduleReset=()=>{
      clearTimeout(leaveTimer);
      leaveTimer=setTimeout(resetBands, 45);
    };
    const skSvg=el.querySelector('svg');
    if(skSvg) skSvg.addEventListener('mouseleave', scheduleReset);
    el.querySelectorAll('.sk-hit').forEach(hit=>{
      const i=+hit.dataset.i, f=flows[i];
      const parentVal=f.parentVal||f.src.value;
      const pct=parentVal?f.value/parentVal*100:0;
      const move=e=>{
        const r=card.getBoundingClientRect();
        tt.style.left=(e.clientX-r.left)+'px';
        tt.style.top=(e.clientY-r.top)+'px';
      };
      const enter=e=>{
        clearTimeout(leaveTimer); leaveTimer=0;
        if(activeIdx!==i){
          activeIdx=i;
          const extra=f.tgt.detail?`<br><span style="color:var(--ink2)">${esc(f.tgt.detail)}</span>`:'';
          const head=esc(f.flowTitle||`${f.src.name} → ${f.tgt.name}`);
          tt.innerHTML=`${head}<br>${_f0(f.value)} · 占${esc(f.parent)} ${pct.toFixed(1)}%${extra}`;
          tt.classList.add('on');
          bands.forEach((b,bi)=>{ b.style.fillOpacity = bi===i ? '.62' : '.18'; });
        }
        move(e);
      };
      hit.addEventListener('mouseenter',enter);
      hit.addEventListener('mousemove',move);
      hit.addEventListener('mouseleave',e=>{
        const rel=e.relatedTarget;
        if(!rel || !rel.classList || !rel.classList.contains('sk-hit')) scheduleReset();
      });
    });

    if(mode==='actual' && hasActual){
      const ml=ca.months_list||[];
      const rangeTxt=ml.length>1?`${ml[0]} ~ ${ml[ml.length-1]}`:(ca.as_of||'');
      if(hintEl) hintEl.textContent=`近 ${ca.months} 个月记账实际 · ${rangeTxt}`;
      if(snEl){
        const avgSave=(income-netSpend)/ca.months;
        const tail=avgSave>=0?`月均储蓄 ${_f0(avgSave)}`:`月均超支 ${_f0(Math.abs(avgSave))}`;
        const reimbTxt=[reimb>0?`已对冲差旅报销 ${_f0(reimb)}`:'', repayOff>0?`代付回款 ${_f0(repayOff)}`:''].filter(Boolean).join(' + ');
        const offPrefix=reimbTxt?`，${reimbTxt}`:'';
        let invTxt='';
        if(invBuy>0 || invSell>0){
          if(invNet>=0){
            const extra=invNet>save && save>0?`，其中动用前期留存 ${_f0(invNet-save)}`:'';
            invTxt=`；期间投资净买入 ${_f0(invNet)}（买入 ${_f0(invBuy)} − 卖出 ${_f0(invSell)}${extra}）`;
          }else{
            invTxt=`；期间投资净赎回 ${_f0(Math.abs(invNet))}（买入 ${_f0(invBuy)} − 卖出 ${_f0(invSell)}）`;
          }
        }
        snEl.textContent=`统计窗口 ${rangeTxt}：个人净消费 ${_f0(netSpend)}（核心 ${_f0(ca.core_expense_total||0)} + 非核心/大额 ${_f0(ca.non_core_expense_total||0)}${offPrefix}）；${tail}${invTxt}。`;
      }
    }else{
      if(hintEl) hintEl.textContent='年度预算口径 · 收入 → 消费/储蓄 → 去向';
      if(snEl){
        const dcaItems=((DATA.dca&&DATA.dca.items)||[]).filter(i=>Number(i.amount)>0);
        const partsTxt=dcaItems.length
          ? dcaItems.map(i=>`${i.name} ${fmt(Number(i.amount)*12)}`)
          : [
              ...(baseEq>0?[`权益 ${fmt(baseEq*12)}`]:[]),
              ...(baseBond>0?[`债券 ${fmt(baseBond*12)}`]:[]),
            ];
        const planAnnual=dcaItems.length?dcaItems.reduce((s,i)=>s+Number(i.amount)*12,0):(baseEq+baseBond)*12;
        const scaledNote=planAnnual>save && save>0?'（按可储蓄额等比缩减）':'';
        snEl.textContent=`收入按当前口径 ${_f0(income)}，支出按年预算 ${_f0(spend)}；定投按当前月计划 × 12（${partsTxt.join(' + ')||'暂停'}）${scaledNote}；剩余为现金留存。`;
      }
    }
  }

  if(tabsEl){
    tabsEl.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>renderSankey(b.dataset.m)));
  }
  renderSankey(mode);
})();

/* ---- badges ---- */
(function(){
  const el=document.getElementById('badges');
  if(!el) return;
  const wr=(RULES.fi && RULES.fi.primary_wr) || 0.035;
  const passive=FI_BASE*wr;
  const util=(expList.find(e=>e.name==='水电燃气')||{}).value||0;
  const cashNet = CASH ? Math.max(0, CASH.value - (h.debt || 0)) : 0;
  const cashMonths=(CASH&&cf.spend)?cashNet/(cf.spend/12):0;
  const rate=cf.income?cf.save/cf.income*100:0;
  const dca=DATA.dca||{};
  const rawStart = dca.start ? new Date(String(dca.start)+'T00:00:00') : null;
  const start = (rawStart && !isNaN(rawStart.getTime())) ? rawStart : null;
  const now=new Date();
  let months=0;
  if(start&&now>=start) months=Math.min(12,(now.getFullYear()-start.getFullYear())*12+(now.getMonth()-start.getMonth())+1);
  const defs=[
    {label:'应急金 ≥2 个月（扣负债）',sub:`${cashMonths.toFixed(1)} / 2 个月`,cur:cashMonths,target:2,done:cashMonths>=2},
    {label:'储蓄率 ≥40%',sub:`${rate.toFixed(1)}% / 40%`,cur:rate,target:40,done:rate>=40},
    {label:`可投资金破 ${_fc(50000)}`,sub:`${_f0(FI_BASE)} / ${_f0(50000)}`,cur:FI_BASE,target:50000,done:FI_BASE>=50000},
    {label:'被动收益覆盖水电',sub:`${_f0(passive)} / ${_f0(util)}（${+(wr*100).toFixed(1)}%）`,cur:passive,target:util,done:util>0&&passive>=util},
    {label:`可投资金破 ${_fc(100000)}`,sub:`${_f0(FI_BASE)} / ${_f0(100000)}`,cur:FI_BASE,target:100000,done:FI_BASE>=100000},
    {label:'定投满 12 个月',sub:start?(months?`${months} / 12 个月`:`${esc(String(dca.start).slice(5))} 启动`):'未设置',cur:months,target:12,done:months>=12},
  ];
  el.innerHTML=defs.map(b=>{
    const p=b.done?100:Math.min(100,b.target?b.cur/b.target*100:0);
    const ic = b.done
      ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>`
      : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M7 12h10"/></svg>`;
    return `<div class="badge ${b.done?'on':''}">
      <span class="b-ic">${ic}</span>
      <span class="b-tx"><b>${b.label}</b><small>${b.sub}</small></span>
      <span class="b-bar"><i style="width:${p.toFixed(0)}%"></i></span>
    </div>`;
  }).join('');
  const bn=document.getElementById('badgesNote');
  if(bn) bn.textContent=`被动收益按 FI 基数 × ${+(wr*100).toFixed(1)}% 估算，不是实际分红；徽章随数据自动更新。`;
})();

/* ---- milestones（并入 FI 进度区） ---- */
const stripEl = document.getElementById('mileStrip');
if(stripEl){
  stripEl.innerHTML = (DATA.milestones || []).map((m, i) => {
    const p = m.target > 0 ? (FI_BASE / m.target * 100) : 0;
    const age = fiAge(m.target);
    const short = String(m.name || '').split(' · ')[0];
    return `<div class="ms" title="${esc(m.name)} · 目标 ${_f0(m.target)}">
      <b><i style="background:var(--s${i+1})"></i>${esc(short)}</b>
      <span>${p.toFixed(1)}%${age ? ` · ${age}岁` : ''}</span></div>`;
  }).join('');
}

/* ---- projection chart & What-If ---- */
const prj = DATA.projection;
let pts = [];
const projTitleEl = document.getElementById('projCardTitle');
if(projTitleEl) projTitleEl.textContent = (typeof PREFS !== 'undefined' && PREFS.goal_mode === 'fire') ? 'FI 增长曲线' : '资产增长曲线';

function drawProjectionChart(annualSave, rate){
  let bal = FI_BASE || prj.balance;
  pts = [{age:prj.start_age, value:bal}];
  const repay = prj.repay_first_year || 0;
  for (let a = prj.start_age; a < prj.end_age; a++){
    const save = annualSave - (a === prj.start_age ? repay : 0);
    bal = (bal + save) * (1 + rate);
    pts.push({age:a+1, value:bal});
  }
  const goalMode = (typeof PREFS !== 'undefined') ? PREFS.goal_mode : 'fire';
  const chartTarget = goalMode === 'fire' ? (h.fi_target || 0) : (goalMode === 'custom' ? (PREFS.custom_goal_amount || 0) : 0);
  const targetLabel = goalMode === 'fire' ? 'FI 主目标' : (PREFS.custom_goal_name || '目标');
  const mc = goalMode === 'fire' ? DATA.fi_mc : null;
  document.getElementById('chartHint').textContent = `实际年化 ${(rate*100).toFixed(1)}% · 年存 ${_fc(annualSave)}`;
  const chartNoteEl = document.getElementById('chartNote');
  if (chartNoteEl) {
    if (mc && (mc.age_p50 != null || mc.age_p25 != null)) {
      const endAge = prj.end_age || 55;
      const fma = a => (a == null || a > endAge) ? `${endAge}+` : String(a);
      let noteTxt = `历史抽样 · ${mc.basis||'2009+去极端'}：到达年龄 P25 / P50 / P75 为 ${fma(mc.age_p25)} / ${fma(mc.age_p50)} / ${fma(mc.age_p75)} 岁`;
      if (mc.full && mc.full.age_p50 != null) noteTxt += `，全历史中位 ${fma(mc.full.age_p50)} 岁`;
      noteTxt += '；阴影为同期余额 P25–P75 区间。';
      chartNoteEl.textContent = noteTxt;
    } else {
      chartNoteEl.textContent = '';
    }
  }

  const W=560,H=240,L=48,R=16,T=12,B=30, PW=W-L-R, PH=H-T-B;
  const mcVals = (mc && mc.p75) ? mc.p75 : [];
  const maxY=Math.max(10000, chartTarget, ...pts.map(p=>p.value), ...mcVals)*1.06;
  const ageSpan=Math.max(1, prj.end_age-prj.start_age);
  const x=a=>L+(a-prj.start_age)/ageSpan*PW;
  const y=v=>T+(1-v/maxY)*PH;

  const rawStep=maxY/4, stepPow=Math.pow(10, Math.floor(Math.log10(rawStep)));
  const stepNorm=rawStep/stepPow;
  const gridStep=(stepNorm<=1?1:stepNorm<=2?2:stepNorm<=5?5:10)*stepPow;
  const gridVals=[]; for(let v=0; v<=maxY+1e-6; v+=gridStep) gridVals.push(v);
  const grid = gridVals.map(v=>`
    <line x1="${L}" y1="${y(v)}" x2="${W-R}" y2="${y(v)}" stroke="var(--grid)" stroke-width="1"/>
    <text class="pv-svg" x="${L-8}" y="${y(v)+4}" text-anchor="end" font-size="10.5" fill="var(--ink2)">${_fc(v)}</text>`).join('');

  const xTicks=[];
  for(let i=0;i<5;i++){
    const a=Math.round(prj.start_age + (prj.end_age-prj.start_age)*i/4);
    if(!xTicks.includes(a)) xTicks.push(a);
  }
  const xTicksHtml=xTicks.map(a=>`<text x="${x(a)}" y="${H-16}" text-anchor="middle" font-size="10.5" fill="var(--ink2)">${a}岁</text>`).join('');

  const line = pts.map((p,i)=>`${i?'L':'M'}${x(p.age).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ');
  const area = `${line} L${x(pts[pts.length-1].age).toFixed(1)},${y(0)} L${x(pts[0].age).toFixed(1)},${y(0)} Z`;
  const hitPt = chartTarget > 0 ? pts.find(p=>p.value>=chartTarget) : null;
  const lastPt = pts[pts.length-1];
  const targetY=chartTarget > 0 ? y(chartTarget) : 0;

  let mcBand='';
  if(mc && mc.ages && mc.p25 && mc.p75 && mc.ages.length === mc.p25.length){
    const topPts = mc.ages.map((a,i)=>`${i?'L':'M'}${x(a).toFixed(1)},${y(mc.p75[i]).toFixed(1)}`).join(' ');
    const botPts = mc.ages.slice().reverse().map((a,i)=>{
      const idx = mc.ages.length-1-i;
      return `L${x(a).toFixed(1)},${y(mc.p25[idx]).toFixed(1)}`;
    }).join(' ');
    mcBand = `<path d="${topPts} ${botPts} Z" fill="var(--s1)" fill-opacity=".12"/>`;
  }

  const chartEl = document.getElementById('chart');
  const oldSvg = chartEl.querySelector('svg');
  if(oldSvg) oldSvg.remove();
  chartEl.insertAdjacentHTML('afterbegin', `
  <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="净资产随年龄增长曲线">
    <defs>
      <linearGradient id="ag" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="var(--s1)" stop-opacity="0.18"/>
        <stop offset="100%" stop-color="var(--s1)" stop-opacity="0.02"/>
      </linearGradient>
    </defs>
    ${grid}${xTicksHtml}
    ${chartTarget > 0 ? `<line x1="${L}" y1="${targetY}" x2="${W-R}" y2="${targetY}" stroke="var(--axis)" stroke-width="1"/>
    <text class="pv-svg" x="${L+6}" y="${targetY-7}" font-size="10.5" fill="var(--ink2)">${esc(targetLabel)} ${_fc(chartTarget)}</text>` : ''}
    ${mcBand}
    <path d="${area}" fill="url(#ag)"/>
    <path d="${line}" fill="none" stroke="var(--s1)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    ${hitPt
      ? `<circle cx="${x(hitPt.age)}" cy="${y(hitPt.value)}" r="5" fill="var(--s1)" stroke="var(--surface)" stroke-width="2"/>
         <text x="${Math.min(x(hitPt.age)+10, W-R-34)}" y="${y(hitPt.value)+4}" font-size="11" font-weight="600" fill="var(--ink)">${hitPt.age} 岁</text>`
      : (chartTarget > 0 ? `<text x="${W-R-4}" y="${Math.max(T+12, y(lastPt.value)-8)}" text-anchor="end" font-size="10.5" fill="var(--ink2)">${prj.end_age} 岁未达标</text>` : '')}
    <line class="xhair" x1="0" x2="0" y1="${T}" y2="${H-B}" stroke="var(--axis)" stroke-width="1" opacity="0"/>
    <circle class="xdot1" r="4" fill="var(--s1)" stroke="var(--surface)" stroke-width="2" opacity="0"/>
    <rect id="hit" x="${L}" y="${T}" width="${PW}" height="${PH}" fill="transparent"/>
  </svg>`);

  const svg=chartEl.querySelector('svg');
  const tt=document.getElementById('tt');
  const xh=svg.querySelector('.xhair'), xd1=svg.querySelector('.xdot1');
  svg.addEventListener('mousemove', e=>{
    const r=svg.getBoundingClientRect();
    const px=(e.clientX-r.left)/r.width*W;
    let best=pts[0], bd=1e9;
    for(const p of pts){ const d=Math.abs(x(p.age)-px); if(d<bd){bd=d;best=p;} }
    const cxp=x(best.age), cyp=y(best.value);
    xh.setAttribute('x1', cxp); xh.setAttribute('x2', cxp); xh.setAttribute('opacity', 1);
    xd1.setAttribute('cx', cxp); xd1.setAttribute('cy', cyp); xd1.setAttribute('opacity', 1);
    tt.innerHTML=`<b>${best.age} 岁</b><br>预期资产 ${_f0(best.value)}`;
    tt.style.left=(cxp/W*100)+'%';
    tt.style.top=(cyp/H*100)+'%';
    tt.classList.add('on');
  });
  svg.addEventListener('mouseleave', ()=>{
    xh.setAttribute('opacity', 0); xd1.setAttribute('opacity', 0);
    tt.classList.remove('on');
  });
}

const wiSave=document.getElementById('wiSave'), wiRate=document.getElementById('wiRate');
function syncWhatIf(){
  const mSave=+wiSave.value, rPct=+wiRate.value;
  document.getElementById('wiSaveVal').textContent=_f0(mSave)+'/月';
  document.getElementById('wiRateVal').textContent=rPct.toFixed(1)+'%';
  drawProjectionChart(mSave*12, rPct/100);
}
function resetWhatIf(){
  const mExact = Math.max(0, Math.round(prj.annual_save / 12));
  const dynMax = Math.max(20000, Math.ceil(Math.max(1000, mExact) * 2.5 / 1000) * 1000);
  wiSave.max = String(dynMax);
  wiSave.value = Math.min(dynMax, Math.round(mExact/200)*200);
  const rExact = +(prj.rate * 100).toFixed(1);
  const rMin = (wiRate.min !== undefined && wiRate.min !== '') ? Number(wiRate.min) : 0;
  const rMax = (wiRate.max !== undefined && wiRate.max !== '') ? Number(wiRate.max) : 12;
  if(rExact > rMax) wiRate.max = String(Math.ceil(rExact + 2));
  wiRate.value = Math.max(Number.isFinite(rMin) ? rMin : 0, rExact);
  document.getElementById('wiSaveVal').textContent=_f0(mExact)+'/月';
  document.getElementById('wiRateVal').textContent=(+wiRate.value).toFixed(1)+'%';
  drawProjectionChart(prj.annual_save, prj.rate);
}
[wiSave, wiRate].forEach(el=>el.addEventListener('input', syncWhatIf));
document.getElementById('wiReset').addEventListener('click', resetWhatIf);
resetWhatIf();

/* ---- fi scenarios ---- */
{
  const pr=DATA.projection, target=DATA.hero.fi_target, maxAge=Math.max(55, pr.end_age||55);
  const rates=(RULES.scenario_rates||[0.0244,0.0322,0.039,0.0439,0.0537]);
  const startBal=FI_BASE||pr.balance, repay=pr.repay_first_year||0;
  function simScenario(annualSave, r){
    let bal=startBal, prin=startBal, hit=null, hitPrin=startBal, hitBal=startBal;
    for(let a=pr.start_age;a<maxAge;a++){
      const save=annualSave-(a===pr.start_age?repay:0);
      prin+=save;
      bal=(bal+save)*(1+r);
      if(hit===null && bal>=target){ hit=a+1; hitPrin=prin; hitBal=bal; }
    }
    const finalPrin=hit?hitPrin:prin, finalBal=hit?hitBal:bal;
    const compPct=finalBal>0?Math.max(0,Math.min(99,Math.round((finalBal-finalPrin)/finalBal*100))):0;
    return {r, hit, prin:finalPrin, finalBal, compPct};
  }
  let baseRateIdx=0, bestDiff=1e9;
  rates.forEach((r,i)=>{ const d=Math.abs(r-(pr.rate||0)); if(d<bestDiff){bestDiff=d;baseRateIdx=i;} });
  const rows=rates.map(r=>simScenario(pr.annual_save, r));
  const baseM=Math.round((pr.annual_save||0)/12);
  const mCands=[Math.max(2000,Math.round(baseM*0.8/500)*500), baseM, Math.round(baseM*1.25/500)*500, Math.round(baseM*1.5/500)*500];
  const mRows=[];
  for(const m of mCands){
    let v=m;
    while(mRows.length && v<=mRows[mRows.length-1]) v+=500;
    mRows.push(v);
  }
  const baseSim=rows[baseRateIdx];
  const fmtM=m=>((typeof isEn==='function'&&isEn())||_cc()!=='CNY')?`${_cs()}${_fc(m)}`:(m>=10000?`${_cs()}${(m/10000).toFixed(1)}w`:`${_cs()}${(m/1000).toFixed(1)}k`);
  const matrixHtml=`
    <div class="fi-matrix-wrap">
      <div class="fm-head"><b>储蓄 × 收益 敏感度（岁）</b><span>悬停看复利 · 点击联动曲线</span></div>
      <div class="fm-grid">
        <div class="fm-rh fm-corner">月存\\年化</div>
        ${rates.map(r=>`<div class="fm-ch">${(r*100).toFixed(1)}%</div>`).join('')}
        ${mRows.map(m=>{
          const isBaseRow=m===baseM;
          return `<div class="fm-rh${isBaseRow?' is-base':''}">${fmtM(m)}</div>` + rates.map((r,ri)=>{
            const s=simScenario(m*12, r);
            const isBase=isBaseRow && ri===baseRateIdx;
            const cls=!s.hit?'miss':(s.hit<=50?'fast':(s.hit<=54?'mid':'slow'));
            return `<button type="button" class="fm-cell ${cls}${isBase?' is-base is-sel':''}" data-m="${m}" data-r="${r}" data-hit="${s.hit||0}" data-comp="${s.compPct}">${s.hit?s.hit:maxAge+'+'}</button>`;
          }).join('');
        }).join('')}
      </div>
      <div class="fm-readout" id="fmReadout">
        <div class="fm-ro-top">
          <span class="fm-ro-main" id="fmRoMain"></span>
          <span class="fm-ro-comp" id="fmRoComp"></span>
        </div>
        <div class="fm-ro-bar"><i class="fm-ro-prin" id="fmRoPrin"></i><i class="fm-ro-compbar" id="fmRoCompBar"></i></div>
        <div class="fm-ro-leg"><span id="fmRoLegL"></span><span id="fmRoLegR"></span></div>
      </div>
    </div>`;
  const scenEl=document.getElementById('scenarios');
  scenEl.innerHTML=matrixHtml;
  function updateReadout(m, r, hit, comp){
    const roMain=document.getElementById('fmRoMain');
    const roComp=document.getElementById('fmRoComp');
    const roPrin=document.getElementById('fmRoPrin');
    const roCompBar=document.getElementById('fmRoCompBar');
    const roLegL=document.getElementById('fmRoLegL');
    const roLegR=document.getElementById('fmRoLegR');
    if(!roMain) return;
    if(!hit){
      roMain.innerHTML=`月存 ${_f0(m)} × ${(r*100).toFixed(1)}% · <b>${maxAge} 岁前未达 FI</b>`;
    }else{
      let deltaHtml='<span class="fm-ro-delta flat">当前基准</span>';
      if(baseSim && baseSim.hit){
        const d=hit-baseSim.hit;
        if(d<0) deltaHtml=`<span class="fm-ro-delta fast">提前 ${Math.abs(d)} 年</span>`;
        else if(d>0) deltaHtml=`<span class="fm-ro-delta slow">延后 ${d} 年</span>`;
        else if(m!==baseM || Math.abs(r-rates[baseRateIdx])>1e-6) deltaHtml='<span class="fm-ro-delta flat">同基准</span>';
      }
      roMain.innerHTML=`月存 ${_f0(m)} × ${(r*100).toFixed(1)}% · <b>${hit} 岁 FI</b>${deltaHtml}`;
    }
    if(roComp) roComp.textContent=`复利占比 ${comp}%`;
    if(roPrin) roPrin.style.width=`${100-comp}%`;
    if(roCompBar) roCompBar.style.width=`${comp}%`;
    if(roLegL) roLegL.textContent=`本金投入 ${100-comp}%`;
    if(roLegR) roLegR.textContent=`复利收益 ${comp}%`;
  }
  updateReadout(baseM, rates[baseRateIdx], baseSim.hit, baseSim.compPct);
  function applyToWhatIf(m, r){
    if(typeof wiSave==='undefined' || typeof wiRate==='undefined' || !wiSave || !wiRate) return;
    wiSave.value=Math.min(+wiSave.max, Math.max(+wiSave.min, Math.round(m/200)*200));
    wiRate.value=Math.min(+wiRate.max, Math.max(+wiRate.min, +(r*100).toFixed(1)));
    [wiSave, wiRate].forEach(el=>{
      const mn=+el.min||0, mx=+el.max||100, v=+el.value||0;
      if(el.style && el.style.setProperty) el.style.setProperty('--val-pct', ((v-mn)/(mx-mn)*100).toFixed(1)+'%');
    });
    if(typeof syncWhatIf==='function') syncWhatIf();
    if(typeof toast==='function') toast(`已联动 FI 增长曲线：月存 ${_f0(m)} · 年化 ${(r*100).toFixed(1)}%`);
  }
  if(scenEl && scenEl.querySelectorAll){
    const cells=scenEl.querySelectorAll('.fm-cell');
    cells.forEach(cell=>{
      const onPreview=()=>updateReadout(+cell.dataset.m, +cell.dataset.r, +cell.dataset.hit, +cell.dataset.comp);
      cell.addEventListener('mouseenter', onPreview);
      cell.addEventListener('focus', onPreview);
      cell.addEventListener('click', ()=>{
        cells.forEach(c=>c.classList.remove('is-sel'));
        cell.classList.add('is-sel');
        onPreview();
        applyToWhatIf(+cell.dataset.m, +cell.dataset.r);
      });
    });
    const gridEl=scenEl.querySelector('.fm-grid');
    if(gridEl){
      gridEl.addEventListener('mouseleave', ()=>{
        const sel=scenEl.querySelector('.fm-cell.is-sel') || scenEl.querySelector('.fm-cell.is-base');
        if(sel) updateReadout(+sel.dataset.m, +sel.dataset.r, +sel.dataset.hit, +sel.dataset.comp);
      });
    }
  }
}

/* ---- post-FI asset trajectory ---- */
(function(){
  const el=document.getElementById('postChart');
  if(!el) return;
  const PF = RULES.post_fi || {switch_age:60, end_age:85, early_rate:0.035, late_rate:0.12};
  const FI=Number(h.fi_target)||0, R=Number(prj.rate)||0, START=fiAge(FI) || PF.start_age || 45, END=Math.max(START+1, PF.end_age || 85), SWITCH=PF.switch_age || 60;
  const SPEND = h.spend_fi || (DATA.cashflow && DATA.cashflow.spend) || 60000;
  const earlyPct=+(PF.early_rate*100).toFixed(1), latePct=+(PF.late_rate*100).toFixed(1);
  const ph=document.getElementById('postHint');
  const med = Number(h.medical_annual) || 0;
  if(ph) ph.textContent=START+' 岁起 · 今日购买力'+(med>0?'（含医保 '+_f0(med)+'/年）':'');
  const pl=document.getElementById('postLeg');
  if(pl) pl.innerHTML=`<span><i style="background:var(--s1)"></i>固定 ${earlyPct}% 提款</span><span><i class="dash"></i>${SWITCH} 岁后按 ${latePct}% 提款</span>`;
  const W=520,H=200,L=46,Rr=16,T=12,B=26, PW=W-L-Rr, PH=H-T-B;

  function trace(fixedSpend, lateRate){
    let b=FI; const out=[{age:START,value:b}];
    for(let a=START;a<END;a++){
      const w = (lateRate!=null && a>=SWITCH) ? Math.max(fixedSpend, b*lateRate) : fixedSpend;
      b = Math.max(0, b - w);
      b = b * (1 + R);
      out.push({age:a+1,value:b});
    }
    return out;
  }
  const keep=trace(SPEND, null);
  const burn=trace(SPEND, PF.late_rate);

  const maxY=Math.max(10000, ...keep.map(p=>p.value), ...burn.map(p=>p.value))*1.08;
  const x=a=>L+(a-START)/Math.max(1,END-START)*PW;
  const y=v=>T+(1-v/maxY)*PH;
  const path=arr=>arr.map((p,i)=>`${i?'L':'M'}${x(p.age).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ');
  const tickAges = [];
  for(let i=0;i<=4;i++){
    const a = Math.round(START + (END - START) * i / 4);
    if(!tickAges.includes(a)) tickAges.push(a);
  }
  const ticks=tickAges.map(a=>`<text x="${x(a)}" y="${H-10}" text-anchor="middle" font-size="10" fill="var(--ink2)">${a}岁</text>`).join('');
  const gy=[0,maxY/2,maxY].map(v=>`<line x1="${L}" y1="${y(v)}" x2="${W-Rr}" y2="${y(v)}" stroke="var(--grid)"/>
    <text class="pv-svg" x="${L-6}" y="${y(v)+3}" text-anchor="end" font-size="9.5" fill="var(--ink2)">${_fc(v)}</text>`).join('');

  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">
    ${gy}${ticks}
    <path d="${path(keep)}" fill="none" stroke="var(--s1)" stroke-width="1.8"/>
    <path d="${path(burn)}" fill="none" stroke="var(--s2)" stroke-width="1.8" stroke-dasharray="5 4"/>
    <circle cx="${x(END)}" cy="${y(keep[keep.length-1].value)}" r="3.5" fill="var(--s1)"/>
    <circle cx="${x(END)}" cy="${y(burn[burn.length-1].value)}" r="3.5" fill="var(--s2)"/>
    <line class="pxh" x1="0" x2="0" y1="${T}" y2="${H-B}" stroke="var(--axis)" stroke-width="1" opacity="0"/>
    <circle class="pxd1" r="4" fill="var(--s1)" stroke="var(--surface)" stroke-width="2" opacity="0"/>
    <circle class="pxd2" r="4" fill="var(--s2)" stroke="var(--surface)" stroke-width="2" opacity="0"/>
  </svg>`;
  const tt=document.createElement('div');
  tt.className='tt';
  el.appendChild(tt);
  const svg=el.querySelector('svg');
  const pxh=svg.querySelector('.pxh'), pxd1=svg.querySelector('.pxd1'), pxd2=svg.querySelector('.pxd2');
  svg.addEventListener('mousemove', e=>{
    const r=svg.getBoundingClientRect();
    const px=(e.clientX-r.left)/r.width*W;
    const age=Math.max(START, Math.min(END, Math.round(START + (px-L)/PW*(END-START))));
    const k=keep[age-START], b=burn[age-START];
    if(!k || !b) return;
    const cxp=x(age), cy1=y(k.value), cy2=y(b.value);
    pxh.setAttribute('x1', cxp); pxh.setAttribute('x2', cxp); pxh.setAttribute('opacity', 1);
    pxd1.setAttribute('cx', cxp); pxd1.setAttribute('cy', cy1); pxd1.setAttribute('opacity', 1);
    pxd2.setAttribute('cx', cxp); pxd2.setAttribute('cy', cy2); pxd2.setAttribute('opacity', 1);
    const diff=k.value-b.value;
    tt.innerHTML=`<b>${age} 岁</b><br>${earlyPct}% 提款 ${_f0(k.value)}<br>${SWITCH} 岁后 ${latePct}% ${_f0(b.value)}${diff>1?`（少 ${_f0(diff)}）`:''}`;
    tt.style.left=(cxp/W*100)+'%';
    tt.style.top=(Math.min(cy1,cy2)/H*100)+'%';
    tt.classList.add('on');
  });
  svg.addEventListener('mouseleave', ()=>{
    pxh.setAttribute('opacity',0); pxd1.setAttribute('opacity',0); pxd2.setAttribute('opacity',0);
    tt.classList.remove('on');
  });
  const k90=keep[keep.length-1].value, b90=burn[burn.length-1].value;
  const mcPost = DATA.fi_mc;
  let survTxt = '';
  if(mcPost && mcPost.survival_35 != null){
    const rw = esc(mcPost.ret_weights || '60/40');
    const gl35 = mcPost.survival_35_glide != null ? esc(`${mcPost.survival_35_glide}%/${(mcPost.full&&mcPost.full.survival_35_glide)||'—'}%`) : null;
    const gl40 = mcPost.survival_40_dyn_glide != null ? esc(`${mcPost.survival_40_dyn_glide}%/${(mcPost.full&&mcPost.full.survival_40_dyn_glide)||'—'}%`) : null;
    survTxt = gl35
      ? ` ｜ ${END}岁存活率（${rw}退休滑行，2009+/全历史）：3.5% ${gl35}；4%动态 ${gl40}（若硬扛${esc(mcPost.weights||'90/10')}：${esc(mcPost.survival_35)}%/${esc((mcPost.full&&mcPost.full.survival_35)||'—')}%）`
      : ` ｜ ${END}岁历史存活率（2009+/全历史）：3.5% ${esc(mcPost.survival_35)}%/${esc((mcPost.full&&mcPost.full.survival_35)||'—')}%；4%动态 ${esc(mcPost.survival_40_dyn)}%/${esc((mcPost.full&&mcPost.full.survival_40_dyn)||'—')}%`;
  }
  document.getElementById('postNote').innerHTML =
    `<span style="color:var(--s1)">■</span> 固定支出 ${_f0(SPEND)}/年：${END} 岁 ${_f0(k90)}　` +
    `<span style="color:var(--s2)">■</span> ${SWITCH} 岁后 ${latePct}%：${END} 岁 ${_f0(b90)}${survTxt}`;
})();

/* ---- tables ---- */
function buildTables(){
  const curTotal = (DATA.assets || []).reduce((s, a) => s + (Number(a.value) || 0), 0);
  const rowsA = DATA.assets.map(a=>`<tr><td${assetCat(a) !== 'cash' ? ' data-no-i18n' : ''}>${esc(a.name)}</td><td class="num">${fmt(a.value)}</td><td class="num">${pct(a.value,curTotal).toFixed(1)}%</td></tr>`).join('');
  const rowsE = expList.map(e=>`<tr><td>${esc(e.name)}</td><td class="num">${fmt(e.value)}</td><td class="num">${pct(e.value,expSum).toFixed(1)}%</td></tr>`).join('');
  const rowsP = pts.filter((p,i)=>i%2===0||i===pts.length-1).map(p=>`<tr><td>${p.age} 岁</td><td class="num">${fmt(p.value)}</td></tr>`).join('');
  document.getElementById('tables').innerHTML = `
    <h2>表格视图</h2>
    <p class="hint" style="margin-bottom:8px">资产配置</p>
    <table><thead><tr><th>科目</th><th class="num">金额</th><th class="num">占比</th></tr></thead><tbody>${rowsA}</tbody></table>
    <p class="hint" style="margin:18px 0 8px">支出构成</p>
    <table><thead><tr><th>科目</th><th class="num">年金额</th><th class="num">占比</th></tr></thead><tbody>${rowsE}</tbody></table>
    <p class="hint" style="margin:18px 0 8px">FI 增长投影（${(prj.rate*100).toFixed(1)}%）</p>
    <table><thead><tr><th>年龄</th><th class="num">可投资金</th></tr></thead><tbody>${rowsP}</tbody></table>`;
}
