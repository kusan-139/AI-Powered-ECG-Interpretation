for (const form of document.querySelectorAll(".credential-decision")) {
  const choice = form.elements.namedItem("action");
  function refresh() {
    for (const label of form.querySelectorAll("[data-for]")) {
      const on = label.dataset.for.split(" ").includes(choice.value);
      const control = label.querySelector("input, select");
      label.hidden = !on;
      control.disabled = !on;
      control.required = on;
      if (!on) {
        if (control.type === "checkbox") control.checked = false;
        else control.value = "";
      }
    }
  }
  choice.addEventListener("change", refresh);
  refresh();
}
