const fs=require('fs'), {JSDOM}=require('jsdom');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const i=html.indexOf('window.MathJax=');
const cfg=html.slice(i, html.indexOf('</script>', i));
const dom=new JSDOM('<!doctype html><html><body></body></html>',
  {runScripts:'outside-only',pretendToBeVisual:true});
const w=dom.window;
w.eval(cfg);
w.eval(fs.readFileSync(__dirname+'/../static/mathjax-3.2.2-tex-svg.js','utf8'));
(async()=>{
  const M=w.MathJax; await M.startup.promise;
  const TEXT=[
    '[PDF 20/58 页] 模型 qwen3-vl-8b · 识别完成',
    '[逐字] 这是识别出来的原文',
    '权重取值范围 [-10,10] 与 [0,1]',
    '基线取 (AdamW) 的默认值，支持 (A/B) 测试',
    '[存疑] 第 3 页图表标注不清',
    '[已截断] 共 58 页只解析了前 20 页',
    '$E=mc^2$ 是行内公式，$$P=\\sum_{i=1}^{n} w_i s_i$$ 是独占一行',
    '\\(a^2+b^2\\) 与 \\[E=mc^2\\] 也应正常'
  ].join('\n');
  const div=w.document.createElement('div');
  div.textContent=TEXT;
  w.document.body.appendChild(div);
  await M.typesetPromise([div]);
  const all=div.querySelectorAll('mjx-container').length;
  const disp=div.querySelectorAll('mjx-container[display="true"]').length;
  const txt=div.textContent||'';
  console.log(JSON.stringify({all,disp,
    hasZhuzi:txt.indexOf('[逐字]')>=0,
    hasPdf:txt.indexOf('[PDF 20/58 页]')>=0,
    hasAdamW:txt.indexOf('(AdamW)')>=0,
    hasRange:txt.indexOf('[-10,10]')>=0}));
})().catch(e=>{console.log('ERR',String(e));process.exit(1)});
