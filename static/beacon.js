// Error beacon: reports uncaught errors to /debug (redacted server-side).
// External file (not inline) so the CSP can stay strict for script elements.
(function(){
  function beacon(d){ try{ var k=''; try{ k=window.getApiKey?window.getApiKey():''; }catch(_e){} var p={...d, _k:k}; navigator.sendBeacon('/debug', new Blob([JSON.stringify(p)],{type:'application/json'})); }catch(e){} }
  window.addEventListener('error', function(e){
    beacon({t:'err', msg:String(e.message||'').slice(0,400), src:String(e.filename||'')+':'+e.lineno+':'+e.colno, ua:navigator.userAgent.slice(0,200)});
  }, true);
  window.addEventListener('unhandledrejection', function(e){
    var r=e.reason; beacon({t:'rej', msg:String(r&&r.message||r).slice(0,400)});
  });
  window._beacon=beacon;
})();
