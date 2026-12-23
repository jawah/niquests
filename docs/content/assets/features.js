(() => {
  const cloud = document.querySelector(".feature-cloud");
  const slots = [...cloud.querySelectorAll(".feature-slot")];
  const groups = slots.map(slot => [...slot.children]);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  // Keep the live editor next to the introduction on phones and wide split screens.
  const demo = document.querySelector(".landing .demo");
  const facts = document.querySelector(".project-facts");
  const demoFirst = matchMedia("(max-width:48em), (min-width:146rem)");
  function placeFacts() {
    if (demoFirst.matches) demo.after(facts);
    else demo.before(facts);
  }
  placeFacts();
  demoFirst.addEventListener("change",placeFacts);
  let visible = [], pending = [], last, timer, outgoing, tip;
  let inView = false, hovering = false;

  function hideHint() {
    tip?.classList.remove("show-tip","below");
    tip = null;
  }

  function showHint(link) {
    hideHint();
    tip = link;
    link.classList.add("show-tip");
    positionHint();
  }

  function positionHint() {
    if (!tip) return;
    const hint = tip.querySelector("[role=tooltip]");
    const region = tip.closest(".feature-cloud,.project-facts");
    const area = region.getBoundingClientRect();
    const card = tip.getBoundingClientRect();
    const header = document.querySelector(".md-header").getBoundingClientRect();
    const space = hint.offsetHeight + 12;
    const bottomCard = region === cloud && area.bottom - card.bottom < card.height;
    tip.classList.toggle("below", card.top - header.bottom < space || (bottomCard && innerHeight - card.bottom > space));
    // Keep the text inside its section and the pointer centred on the link.
    const left = card.left + (card.width - hint.offsetWidth)/2;
    const shift = Math.max(area.left-left,Math.min(0,area.right-left-hint.offsetWidth));
    hint.style.setProperty("--shift",shift+"px");
  }

  function advance(slot) {
    const current = slot.querySelector("a:not([hidden])");
    const next = current.nextElementSibling || slot.firstElementChild;
    current.hidden = true;
    next.hidden = false;
    next.animate([
      {opacity:0,translate:"0 6px"}, {opacity:1,translate:"0 0"}
    ],{duration:320,easing:"ease-out"});
  }

  function rotate() {
    // Visit every position once in random order before repeating any of them.
    if (!pending.length) pending = visible.slice();
    const choices = pending.filter(slot => slot !== last);
    last = choices[Math.floor(Math.random()*choices.length)];
    pending.splice(pending.indexOf(last),1);
    outgoing = last.querySelector("a:not([hidden])").animate([
      {opacity:1,translate:"0 0"}, {opacity:0,translate:"0 -5px"}
    ],{duration:190,easing:"ease-in"});
    outgoing.onfinish = () => {
      advance(last);
      outgoing = null;
      timer = setTimeout(rotate,2000+Math.random()*800);
    };
  }

  function schedule() {
    clearTimeout(timer);
    // Keep the original link under the pointer even if it had begun to fade.
    outgoing?.cancel();
    outgoing = null;
    const run = inView && !document.hidden && !reduced.matches && !hovering && !cloud.matches(":focus-within");
    cloud.classList.toggle("rotating",run);
    if (run) timer = setTimeout(rotate,4000);
  }

  function layout() {
    const count = slots.filter(slot => getComputedStyle(slot).display !== "none").length;
    if (count !== visible.length && cloud.contains(tip)) hideHint();
    else positionHint();
    if (count === visible.length) return;
    visible = slots.slice(0,count);
    pending = [];
    // The compact grid has fewer positions. Keep all the guides within reach.
    groups.slice(0,count).forEach((group,i) => group.forEach((link,j) => {
      if (link.parentNode !== slots[i]) slots[i].append(link);
      link.hidden = j !== 0;
    }));
    groups.slice(count).flat().forEach((link,i) => {
      visible[i%count].append(link);
      link.hidden = true;
    });
    schedule();
  }

  for (const link of document.querySelectorAll(".feature-cloud a,.project-facts a")) {
    link.addEventListener("pointerenter",event => {
      if (event.pointerType === "mouse") showHint(link);
    });
    link.addEventListener("pointerleave",() => {
      if (tip === link && !link.matches(":focus-visible")) hideHint();
    });
    link.addEventListener("focus",() => {
      if (link.matches(":focus-visible")) showHint(link);
    });
    link.addEventListener("blur",hideHint);
  }
  cloud.addEventListener("pointerenter",() => {
    hovering = true;
    schedule();
  });
  cloud.addEventListener("pointerleave",() => {
    hovering = false;
    schedule();
  });
  cloud.addEventListener("focusin",schedule);
  cloud.addEventListener("focusout",() => queueMicrotask(schedule));
  document.addEventListener("keydown",event => {
    if (event.key === "Escape") hideHint();
  });
  addEventListener("scroll",positionHint,{passive:true});
  layout();
  new ResizeObserver(layout).observe(cloud);
  new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting;
    schedule();
  }).observe(cloud);
  reduced.addEventListener("change",schedule);
  document.addEventListener("visibilitychange",schedule);
})();
