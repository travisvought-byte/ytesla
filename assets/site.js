/* YTESLA: larger-text toggle, cost calculator, recall filter. Everything works without it. */
(function(){
  var root=document.documentElement;
  try{ if(localStorage.getItem('ytesla-big')==='1'){root.classList.add('big');} }catch(e){}
  document.addEventListener('DOMContentLoaded',function(){
    var b=document.getElementById('bigtext');
    if(b){
      b.hidden=false;
      b.setAttribute('aria-pressed',root.classList.contains('big')?'true':'false');
      b.addEventListener('click',function(){
        var on=!root.classList.contains('big');
        root.classList.toggle('big',on);
        b.setAttribute('aria-pressed',on?'true':'false');
        try{localStorage.setItem('ytesla-big',on?'1':'0');}catch(e){}
      });
    }
    var f=document.getElementById('costcalc');
    if(f){
      var out=document.getElementById('costout');
      var n=function(id){var v=parseFloat(f.elements[id].value);return isFinite(v)&&v>=0?v:0;};
      var usd=function(x){return '$'+Math.round(x).toLocaleString('en-US');};
      var calc=function(){
        var miles=n('miles'), eff=n('eff'), home=n('home')/100, sc=n('scprice'), share=Math.min(n('share'),100)/100;
        var mpg=n('mpg'), gas=n('gas');
        var kwh=miles*eff/100;
        var elec=kwh*(1-share)*home+kwh*share*sc;
        var gasCost=mpg>0?miles/mpg*gas:0;
        var permile=miles>0?elec/miles*100:0;
        out.innerHTML='<span class="big-num">'+usd(elec)+' a year to charge</span>'+
          'That is about '+permile.toFixed(1)+' cents a mile. '+
          (gasCost>0?'The same miles in a '+mpg+' mpg car would cost about <strong>'+usd(gasCost)+'</strong> in gas, a difference of <strong>'+usd(gasCost-elec)+'</strong> a year.':'');
      };
      f.addEventListener('input',calc);
      f.addEventListener('submit',function(e){e.preventDefault();calc();});
      calc();
    }
    var sel=document.getElementById('recallmodel');
    if(sel){
      sel.parentNode.hidden=false;
      var rows=document.querySelectorAll('#recalltable tbody tr');
      var count=document.getElementById('recallcount');
      var apply=function(){
        var m=sel.value, shown=0;
        rows.forEach(function(r){var ok=!m||(' '+r.getAttribute('data-models')+' ').indexOf(' '+m+' ')>=0;r.hidden=!ok;if(ok)shown++;});
        if(count)count.textContent=shown+' recall'+(shown===1?'':'s')+' shown';
      };
      sel.addEventListener('change',apply);
      apply();
    }
  });
})();
