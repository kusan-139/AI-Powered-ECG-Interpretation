const role = document.querySelector('select[name="role"]');
const fields = document.getElementById("credential-fields");
function showCredentials() {
  fields.hidden = fields.disabled = role.value !== "researcher";
  for (const field of fields.querySelectorAll("input")) field.required = !fields.disabled;
}
role.addEventListener("change", showCredentials);
showCredentials();
