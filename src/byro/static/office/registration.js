// Also used by the page that converts a previous name, which has no
// configuration for the short names and no "member__" field prefix.
const nameConfigElement = document.getElementById('name-config')
const nameConfig = nameConfigElement ? JSON.parse(nameConfigElement.textContent) : {}
const fieldPrefix = document.currentScript.dataset.fieldPrefix || "id_member__"
// The name fields of each contact type, as in byro.members.models.NAME_FIELDS.
const nameFields = {
  person: ["given_name", "family_name"],
  organization: ["organization_name"],
  role: ["role_name"],
}
const allNameFields = Object.values(nameFields).flat()
const input = (field) => document.getElementById(`${fieldPrefix}${field}`)

const typeField = input("member_contact_type")
const orderField = input("order_name")
const directField = input("direct_address_name")
let directChanged = false
let orderChanged = false

// Without the contact type in the form, new members are persons.
const currentNameFields = () => nameFields[typeField ? typeField.value : "person"] || []

// Show only the name fields of the selected contact type. Hidden fields are
// disabled, so they are not submitted.
const showNameFields = () => {
  const visible = currentNameFields()
  for (const field of allNameFields) {
    const element = input(field)
    if (!element) continue
    const shown = visible.includes(field)
    element.disabled = !shown
    element.closest(".form-group").hidden = !shown
  }
}

const suggestShortNames = () => {
  const name = currentNameFields()
    .map((field) => (input(field) ? input(field).value.trim() : ""))
    .filter(Boolean)
    .join(" ")
  if (!name) return
  const nameParts = name.split(/\s+/)
  const first = nameParts[0]
  const last = nameParts[nameParts.length - 1]
  if (!directChanged) {
    directField.value = nameConfig.direct === "first" ? first : last
  }
  if (!orderChanged) {
    orderField.value = nameConfig.order === "first" ? first : last
  }
}

if (orderField && directField) {
  orderField.addEventListener("input", () => orderChanged = true)
  directField.addEventListener("input", () => directChanged = true)
  for (const field of allNameFields) {
    const element = input(field)
    if (element) element.addEventListener("input", suggestShortNames)
  }
}

if (typeField) {
  typeField.addEventListener("change", () => {
    showNameFields()
    if (orderField && directField) suggestShortNames()
  })
  showNameFields()
}
