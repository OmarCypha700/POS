/** "Ama Mensah" → "AM", "Yaw" → "Y". Empty when there is no name to take letters from. */
export function initials(name) {
  const words = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  const picked = words.length === 1 ? words : [words[0], words.at(-1)];
  return picked.map((word) => Array.from(word)[0].toLocaleUpperCase()).join("");
}
