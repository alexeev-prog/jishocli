
(function(){
  var root=document.documentElement;
  function save(key,value){try{localStorage.setItem(key,value);}catch(e){}}
  var themeBtn=document.querySelector('[data-theme-toggle]');
  function setTheme(theme){
    root.setAttribute('data-theme',theme);
    if(themeBtn){themeBtn.setAttribute('aria-pressed',theme==='dark'?'true':'false');}
    save('jishocli:site-theme',theme);
  }
  if(themeBtn){themeBtn.addEventListener('click',function(){
    setTheme(root.getAttribute('data-theme')==='dark'?'light':'dark');
  });}
  if(themeBtn){themeBtn.setAttribute('aria-pressed',root.getAttribute('data-theme')==='dark'?'true':'false');}
  var densityBtn=document.querySelector('[data-density-toggle]');
  function setDensity(density){
    root.setAttribute('data-density',density);
    if(densityBtn){densityBtn.setAttribute('aria-pressed',density==='compact'?'true':'false');}
    save('jishocli:site-density',density);
  }
  if(densityBtn){
    densityBtn.setAttribute('aria-pressed',(root.getAttribute('data-density')||'comfortable')==='compact'?'true':'false');
    densityBtn.addEventListener('click',function(){
      var compact=(root.getAttribute('data-density')||'comfortable')==='compact';
      setDensity(compact?'comfortable':'compact');
    });
  }
  var accentBtn=document.querySelector('[data-accent-toggle]');
  var swatches=document.querySelector('.swatches');
  if(accentBtn&&swatches){
    accentBtn.addEventListener('click',function(event){
      event.stopPropagation();
      var open=swatches.classList.toggle('open');
      accentBtn.setAttribute('aria-expanded',open?'true':'false');
    });
    document.addEventListener('click',function(event){
      if(!swatches.contains(event.target)&&event.target!==accentBtn){
        swatches.classList.remove('open');accentBtn.setAttribute('aria-expanded','false');
      }
    });
    [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(btn){
      btn.addEventListener('click',function(){
        var accent=btn.getAttribute('data-set-accent');
        root.setAttribute('data-accent',accent);
        [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(other){
          other.setAttribute('aria-pressed',other===btn?'true':'false');
        });
        save('jishocli:site-accent',accent);
      });
    });
  }
  if(swatches){
    [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(btn){
      var active=btn.getAttribute('data-set-accent')===(root.getAttribute('data-accent')||'shu');
      btn.setAttribute('aria-pressed',active?'true':'false');
    });
  }
  var menuBtn=document.querySelector('[data-menu-toggle]');
  var mobileNav=document.querySelector('[data-mobile-nav]');
  if(menuBtn&&mobileNav){
    menuBtn.addEventListener('click',function(){
      var open=mobileNav.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded',open?'true':'false');
    });
    [].forEach.call(mobileNav.querySelectorAll('a'),function(link){
      link.addEventListener('click',function(){
        mobileNav.classList.remove('open');menuBtn.setAttribute('aria-expanded','false');
      });
    });
  }
  document.addEventListener('keydown',function(event){
    if(event.key!=='Escape')return;
    if(mobileNav){mobileNav.classList.remove('open');}
    if(menuBtn){menuBtn.setAttribute('aria-expanded','false');}
    if(swatches){swatches.classList.remove('open');}
    if(accentBtn){accentBtn.setAttribute('aria-expanded','false');}
  });
  var player=document.getElementById('player');
  if(player){
    var buttons=[].slice.call(document.querySelectorAll('[data-audio]'));
    var current=null;
    function clear(){buttons.forEach(function(b){b.classList.remove('is-playing')});}
    buttons.forEach(function(btn){
      btn.addEventListener('click',function(){
        var src=btn.getAttribute('data-audio');
        if(current===btn&&!player.paused){player.pause();return;}
        clear();btn.classList.add('is-playing');current=btn;
        if(player.getAttribute('src')!==src){player.setAttribute('src',src);}
        player.currentTime=0;
        var p=player.play();
        if(p&&p.catch){p.catch(function(){btn.classList.remove('is-playing');});}
      });
    });
    player.addEventListener('ended',function(){clear();current=null;});
    player.addEventListener('pause',function(){clear();});
  }
  var lightbox=document.getElementById('lightbox');
  if(lightbox){
    var lightboxImg=lightbox.querySelector('img');
    var lightboxClose=lightbox.querySelector('.lightbox-close');
    [].forEach.call(document.querySelectorAll('[data-shot]'),function(shot){
      shot.addEventListener('click',function(){
        if(lightboxImg){lightboxImg.setAttribute('src',shot.getAttribute('data-shot'));}
        if(lightbox.showModal){lightbox.showModal();}
      });
    });
    if(lightboxClose){lightboxClose.addEventListener('click',function(){lightbox.close();});}
    lightbox.addEventListener('click',function(event){
      if(event.target===lightbox){lightbox.close();}
    });
  }
  var nodes=[].slice.call(document.querySelectorAll('[data-reveal]'));
  if('IntersectionObserver' in window){
    var io=new IntersectionObserver(function(entries){
      entries.forEach(function(entry){
        if(entry.isIntersecting){entry.target.classList.add('is-in');io.unobserve(entry.target);}
      });
    },{threshold:.12});
    nodes.forEach(function(el,index){
      el.style.transitionDelay=Math.min(index*50,300)+'ms';
      io.observe(el);
    });
  }else{
    nodes.forEach(function(el){el.classList.add('is-in');});
  }
})();
