const enc = new TextEncoder();
const COOKIE = 'stock_admin';
const ttl = 1800;
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const hex = b => [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const digest = async s => hex(await crypto.subtle.digest('SHA-256',enc.encode(s)));
async function sign(secret, message){
  const key=await crypto.subtle.importKey('raw',enc.encode(secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  return hex(await crypto.subtle.sign('HMAC',key,enc.encode(message)));
}
function equal(a,b){if(typeof a!=='string'||typeof b!=='string'||a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
function config(e){
  try{return /^[\w.-]+\/[\w.-]+$/.test(e.GITHUB_REPOSITORY)&&!e.GITHUB_REPOSITORY.includes('OWNER/')&&/^[\w.-]+(?:\/[\w.-]+)*$/.test(e.GITHUB_REF)&&new URL(e.SITE_URL).protocol==='https:'&&e.ADMIN_PASSWORD?.length>=12&&e.ADMIN_DISPATCH_SECRET?.length>=32&&e.GITHUB_ADMIN_TOKEN&&e.AUTH_RATE_LIMIT;}catch{return false;}
}
const headers = {'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"};
const css='*{box-sizing:border-box}body{margin:0;background:#131722;color:#e5e9f0;font:16px system-ui,sans-serif}main{max-width:500px;margin:0 auto;padding:24px 18px}h1{font-size:25px}p{line-height:1.55;color:#c0c9d8}label{display:block;margin:14px 0 7px}input,select,button,a.btn{width:100%;min-height:48px;border-radius:8px;font:inherit;padding:12px;border:1px solid #4c566a}input,select{background:#202633;color:#fff}.section{margin:18px 0;padding:14px;border:1px solid #48556b;border-radius:10px}.section h2{font-size:18px;margin:0 0 8px}.section small{color:#c0c9d8;line-height:1.5}button,a.btn{display:block;text-align:center;text-decoration:none;background:#2856bd;color:#fff;cursor:pointer;margin:12px 0}a{color:#a9cbff}button.secondary,a.secondary{background:#252d3c}.note{border:1px solid #48556b;background:#1c2432;padding:12px;border-radius:8px}';
function page(e,content,status=200,extra={}){return new Response('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>주식 차트 운영 관리</title><style>'+css+'</style><main><h1>운영 관리</h1>'+content+(config(e)?'<p><a href="'+esc(e.SITE_URL)+'">차트로 돌아가기</a></p>':'')+'</main></html>',{status,headers:{...headers,...extra}});}
function login(e,msg='',status=200){return page(e,(msg?'<p class="note" role="alert">'+esc(msg)+'</p>':'')+'<form method="post" action="/login"><label for="password">운영 비밀번호</label><input id="password" name="password" type="password" autocomplete="current-password" maxlength="256" required><button>로그인</button></form>',status);}
const validCode=code=>typeof code==='string'&&code.length<=10&&/^(?:[0-9]{6}|[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)?)$/.test(code);
function validRegistration(code,name,market,exchange){
  if(!name||name!==name.trim()||Array.from(name).length>60||/[\u0000-\u001f\u007f-\u009f<>\u2028\u2029]/u.test(name))return false;
  return market==='KR'?/^\d{6}$/.test(code)&&exchange==='':market==='US'&&validCode(code)&&!/^[0-9]/.test(code)&&['NASDAQ','NYSE','AMEX'].includes(exchange);
}
function admin(e,msg='',status=200){
  const repo='https://github.com/'+e.GITHUB_REPOSITORY;
  return page(e,(msg?'<p class="note" role="status">'+esc(msg)+'</p>':'')+
    '<section class="section"><h2>종목 추가</h2><form method="post" action="/add-symbol">'+
    '<label for="symbol_market">시장</label><select id="symbol_market" name="symbol_market"><option value="KR">국내 주식</option><option value="US">미국 주식</option></select>'+
    '<label for="new_code">종목코드</label><input id="new_code" name="stock_code" autocapitalize="characters" maxlength="10" placeholder="005930 또는 SOXL" required>'+
    '<label for="symbol_name">종목명</label><input id="symbol_name" name="symbol_name" maxlength="60" placeholder="삼성전자 / 미국 반도체 3배" required>'+
    '<label for="symbol_exchange">거래소 (미국 종목만)</label><select id="symbol_exchange" name="symbol_exchange"><option value="">국내 / 해당 없음</option><option value="NASDAQ">NASDAQ</option><option value="NYSE">NYSE (SOXL 포함)</option><option value="AMEX">AMEX</option></select>'+
    '<button>종목 추가 및 데이터 수집</button><small>등록 요청은 GitHub Actions에서 순서대로 처리됩니다. 기존 종목과 데이터는 유지합니다.</small></form></section>'+
    '<section class="section"><h2>데이터 수집</h2><form method="post" action="/dispatch"><label for="stock_code">종목코드 (빈칸: 전체)</label><input id="stock_code" name="stock_code" autocapitalize="characters" maxlength="10" placeholder="005930 또는 SOXL"><button>데이터 수집 요청</button></form></section>'+
    '<a class="btn secondary" href="'+esc(repo+'/actions/workflows/update_data.yml')+'">GitHub 실행 기록</a><a class="btn secondary" href="'+esc(repo+'/blob/HEAD/data/symbols.json')+'">등록된 종목 확인 (GitHub)</a><form method="post" action="/logout"><button class="secondary">로그아웃</button></form>',status);
}
const cookieAttrs='; Path=/; HttpOnly; Secure; SameSite=Strict';
function redirect(cookie){return new Response(null,{status:303,headers:{...headers,Location:'/',...(cookie?{'Set-Cookie':cookie}:{})}});}
async function sessionSignature(e,payload){return sign(e.ADMIN_DISPATCH_SECRET,'session-v1\n'+await digest(e.ADMIN_PASSWORD)+'\n'+payload);}
async function authenticated(req,e){
  const value=(req.headers.get('Cookie')||'').split(';').map(s=>s.trim()).find(s=>s.startsWith(COOKIE+'='))?.slice(COOKIE.length+1);
  if(!value)return false;
  const [expiry,nonce,sig,...rest]=value.split('.');
  const now=Math.floor(Date.now()/1000), n=Number(expiry);
  if(rest.length||!/^\d{10}$/.test(expiry||'')||!/^[-a-f0-9]{36}$/.test(nonce||'')||!/^\w{64}$/.test(sig||'')||n<=now||n>now+ttl)return false;
  return equal(sig,await sessionSignature(e,expiry+'.'+nonce));
}
async function form(req,url){
  if(req.headers.get('Origin')!==url.origin||!req.headers.get('Content-Type')?.startsWith('application/x-www-form-urlencoded'))return null;
  const reader=req.body?.getReader();if(!reader)return null;let size=0,chunks=[];
  while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>2048){await reader.cancel();return null;}chunks.push(value);}
  const raw=new Uint8Array(size);let off=0;for(const v of chunks){raw.set(v,off);off+=v.length;}return new URLSearchParams(new TextDecoder().decode(raw));
}
export default {async fetch(req,e){
  try{
    const url=new URL(req.url);
    if(url.protocol!=='https:'||!config(e))return page(e,'<p>운영 서버 설정이 완료되지 않았습니다.</p>',503);
    const isAuth=await authenticated(req,e);
    if(req.method==='GET'&&url.pathname==='/')return isAuth?admin(e):login(e);
    if(req.method!=='POST'||!['/login','/dispatch','/add-symbol','/logout'].includes(url.pathname))return page(e,'<p>잘못된 요청입니다.</p>',404);
    const data=await form(req,url);if(!data)return page(e,'<p>요청 출처 또는 형식이 올바르지 않습니다.</p>',403);
    const ip=req.headers.get('CF-Connecting-IP')||'unknown';
    if(url.pathname==='/login'){
      const limited=await e.AUTH_RATE_LIMIT.limit({key:'login:'+ip});
      if(!limited.success)return login(e,'요청이 너무 많습니다. 잠시 후 다시 시도하세요.',429);
      const password=data.get('password')||'';
      if(password.length>256||!equal(await digest(password),await digest(e.ADMIN_PASSWORD)))return login(e,'비밀번호가 올바르지 않습니다.',401);
      const payload=(Math.floor(Date.now()/1000)+ttl)+'.'+crypto.randomUUID();
      return redirect(COOKIE+'='+payload+'.'+await sessionSignature(e,payload)+cookieAttrs+'; Max-Age='+ttl);
    }
    if(!isAuth)return login(e,'로그인이 필요합니다.',401);
    if(url.pathname==='/logout')return redirect(COOKIE+'='+cookieAttrs+'; Max-Age=0');
    const limited=await e.AUTH_RATE_LIMIT.limit({key:'dispatch:'+ip});
    if(!limited.success)return admin(e,'요청이 너무 많습니다. 잠시 후 다시 시도하세요.',429);
    const code=(data.get('stock_code')||'').trim().toUpperCase();
    const add=url.pathname==='/add-symbol';
    const name=add?(data.get('symbol_name')||'').trim():'';
    const market=add?(data.get('symbol_market')||''):'';
    const exchange=add?(data.get('symbol_exchange')||''):'';
    if(add&&!validRegistration(code,name,market,exchange))return admin(e,'시장, 종목코드, 종목명, 거래소를 확인하세요. 국내 종목은 거래소를 해당 없음으로 선택하세요.',400);
    if(!add&&code&&!validCode(code))return admin(e,'국내 6자리 코드 또는 미국 영문 티커를 입력하세요.',400);
    const ts=String(Math.floor(Date.now()/1000)), nonce=crypto.randomUUID();
    const fields=[e.GITHUB_REPOSITORY,e.GITHUB_REF,code,ts,nonce];
    if(add)fields.push('add',name,market,exchange);
    const sig=await sign(e.ADMIN_DISPATCH_SECRET,JSON.stringify(fields));
    const inputs={stock_code:code,auth_ts:ts,auth_nonce:nonce,auth_sig:sig};
    if(add)Object.assign(inputs,{op:'add',symbol_name:name,symbol_market:market,symbol_exchange:exchange});
    const response=await fetch('https://api.github.com/repos/'+e.GITHUB_REPOSITORY+'/actions/workflows/update_data.yml/dispatches',{method:'POST',headers:{'Authorization':'Bearer '+e.GITHUB_ADMIN_TOKEN,'Accept':'application/vnd.github+json','Content-Type':'application/json','User-Agent':'stock-admin-worker','X-GitHub-Api-Version':'2022-11-28'},body:JSON.stringify({ref:e.GITHUB_REF,inputs})});
    return response.ok?admin(e,add?'종목 등록 및 수집 요청이 접수됐습니다. Actions 완료 후 차트를 새로고침하세요.':'수집 요청이 접수되었습니다. 완료 여부는 GitHub 실행 기록에서 확인하세요.'):admin(e,'GitHub 실행 요청 실패. 워크플로 파일 및 토큰 권한을 확인하세요.',502);

  }catch{return page(e,'<p>운영 서버 오류입니다. 관리자 설정을 확인하세요.</p>',503);}
}};
