import { api } from "@/services/api/client";

/** Fetch a file from the API and hand it to the browser as a download. Throws on failure. */
export async function downloadFile(path, name) {
  const response = await api.getRaw(path);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
