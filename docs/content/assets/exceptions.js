(() => {
  const {workbench:box,node}=window.niquestsDocs;
  const input=box.querySelector("textarea"), status=box.querySelector("[role=status]");
  const links=box.querySelector(".error-links"), result=box.querySelector(".result");
  const entries=[...document.querySelectorAll(".error-entry")];
  const errors=new Map(entries.map(el=>[el.querySelector("h2").id,el]));
  const names=[...errors.keys()];
  function render(selected="") {
    const query=input.value.trim().toLowerCase();
    const matches=selected ? [selected] : names.filter(n=>n.toLowerCase().includes(query));
    links.replaceChildren();
    status.textContent=selected?"Matched "+selected:matches.length?matches.length+" matching exceptions":"No Niquests exception found. Try a class name.";
    for (const name of matches) {
      const a=node("a",name);
      a.href="#"+name;
      if (name===selected) a.setAttribute("aria-current","true");
      links.append(a);
    }
    for (const [name,entry] of errors) entry.hidden=selected?name!==selected:!matches.includes(name);
    if (selected) result.replaceChildren(errors.get(selected));
    else result.replaceChildren(...entries);
  }
  function reveal() {
    const name=location.hash.slice(1);
    input.value=errors.has(name)?name:"";
    render(input.value);
  }
  function set(name) {
    history.replaceState(null,"",location.pathname+(name?"#"+name:""));
    render(name);
  }
  input.oninput=()=>{
    const tokens=input.value.match(/[A-Za-z_]\w*/g) || [];
    const exact=tokens.reverse().find(word=>errors.has(word));
    set(exact || "");
  };
  box.querySelector("[data-reset]").onclick=()=>{input.value="";set("");input.focus();};
  box.onclick=event=>{
    const a=event.target.closest('a[href^="#"]');
    if (!a || !errors.has(a.hash.slice(1))) return;
    event.preventDefault();
    input.value=a.hash.slice(1);
    set(input.value);
    result.scrollIntoView({block:"nearest"});
  };
  addEventListener("hashchange",reveal);
  reveal();
})();
