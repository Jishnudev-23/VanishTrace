const SOURCES = {
  inbox: "Inbox (.mbox)",
  file_meta: "File metadata",
  hibp: "Have I Been Pwned",
  github: "GitHub",
  maigret: "Maigret",
};
const TYPES = {
  breach: "Data breach",
  commit_email: "Email in public commits",
  username_account: "Username match",
  file_metadata: "File metadata",
};
export const sourceLabel = (s) => SOURCES[s] || s;
export const typeLabel = (t) => {
  const text = TYPES[t] || String(t).replaceAll("_", " ");
  return text[0].toUpperCase() + text.slice(1);
};
