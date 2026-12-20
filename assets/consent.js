/* Cookie bar: a slim strip along the bottom that never blocks the page. Google Analytics is fetched only after Accept;
   "Cookie settings" in the footer reopens the bar, and Decline there switches Google off and removes its cookies.
   GoatCounter is separate and sets no cookies. Google is off on localhost, so previews are not counted. */
(()=>{
const ID='G-C5LMSQ8246',LIVE=location.hostname==='limitara.ai',OFF='ga-disable-'+ID;
let choice=null,loaded=false;
try{choice=localStorage.getItem('cookies')}catch{}  // storage can be blocked: then the choice lasts for this page only

const start=()=>{
 window[OFF]=false;
 if(loaded||!LIVE)return;
 loaded=true;
 const founder=typeof FOUNDER==='undefined'?'':FOUNDER;  // set on the home page for /c/<name> links
 window.dataLayer=window.dataLayer||[];
 window.gtag=function(){dataLayer.push(arguments)};
 gtag('consent','default',{analytics_storage:'granted',ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'});
 gtag('js',new Date());
 gtag('config',ID,{allow_google_signals:false,allow_ad_personalization_signals:false});
 if(founder)gtag('event','founder_'+founder);  // an event, because Google's script ignored campaign settings passed in config
 const s=document.createElement('script');s.async=true;s.src='https://www.googletagmanager.com/gtag/js?id='+ID;document.head.append(s);
};
const stop=()=>{
 window[OFF]=true;
 for(const c of document.cookie.split('; ')){const n=c.split('=')[0];
  if(/^_ga(_|$)/.test(n))for(const d of ['',';domain=.'+location.hostname])document.cookie=n+'=;path=/;max-age=0'+d}
};

document.head.insertAdjacentHTML('beforeend',`<style>
.cookiebar{position:fixed;left:0;right:0;bottom:0;z-index:60;display:flex;align-items:center;justify-content:center;gap:10px 24px;padding:10px var(--gut) calc(10px + env(safe-area-inset-bottom));background:var(--vio);color:#fff;font-size:14px;line-height:1.35}
.cookiebar[hidden]{display:none}.cookiebar p{margin:0}.cookiebar a{text-decoration:underline;white-space:nowrap}
.cookiebar div{display:flex;gap:8px;flex:none}
.cookiebar button{min-height:40px;padding:0 16px;border:1px solid #fff;border-radius:10px;background:none;font-weight:500;cursor:pointer}
.cookiebar button:hover{background:#fff;color:var(--navy)}
.cookiebar :focus-visible{outline:2px solid #FFBE00;outline-offset:2px}.cookieset:focus-visible{outline:2px solid var(--vio);outline-offset:2px}
.cookiebar:not([hidden])~.foot{padding-bottom:110px}
.cookieset{padding:6px 0;border:0;background:none;cursor:pointer}.cookieset:hover{color:var(--navy)}
@media(max-width:700px){.cookiebar{justify-content:space-between;gap:12px;font-size:13px}.cookiebar button{padding:0 11px}}
</style>`);
const bar=document.createElement('section');
bar.className='cookiebar';bar.hidden=choice==='yes'||choice==='no';bar.setAttribute('aria-label','Cookies');
bar.innerHTML='<p>Can we use analytics cookies to improve this site? <a href="#privacy">Privacy Policy</a></p><div><button type="button">Decline</button><button type="button">Accept</button></div>';
document.body.prepend(bar);  // first, so keyboard users reach it without crossing the page
const settings=document.createElement('button');
settings.type='button';settings.className='cookieset';settings.textContent='Cookie settings';
document.querySelector('.f-nav').append(settings);

const [no,yes]=bar.querySelectorAll('button');
const choose=v=>{const back=bar.contains(document.activeElement)&&choice!==null;choice=v;try{localStorage.setItem('cookies',v)}catch{}
 bar.hidden=true;if(back)settings.focus({preventScroll:true});v==='yes'?start():stop()};
no.addEventListener('click',()=>choose('no'));
yes.addEventListener('click',()=>choose('yes'));
settings.addEventListener('click',()=>{bar.hidden=false;no.focus({preventScroll:true})});
document.getElementById('play').addEventListener('click',()=>window.gtag?.('event','film_play'));
if(choice==='yes')start();
})();
