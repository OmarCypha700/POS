/**
 * Shrinking a picture in the browser before it is sent (doc 29 §4.5): the server keeps small
 * images in the business record, so a 4 MB phone photo is resized here, not refused there.
 */

export const MAX_IMAGE_CHARS = 400_000; // what the server accepts (about 300 KB of picture)
export const PICTURE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];

/** The size that fits inside `maxWidth` x `maxHeight`, keeping the shape; never enlarges. */
export function fitWithin(width, height, maxWidth, maxHeight) {
  const scale = Math.min(1, maxWidth / width, maxHeight / height);
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/**
 * The box (left, top, width, height) around everything that is not see-through in RGBA pixels,
 * or null when the picture is entirely clear. Used to cut the empty margins off a logo, so it
 * sits in the middle of its space however much clear padding the file has.
 */
export function opaqueBounds(rgba, width, height, alphaMin = 12) {
  let left = width;
  let top = height;
  let right = -1;
  let bottom = -1;
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      if (rgba[(y * width + x) * 4 + 3] >= alphaMin) {
        if (x < left) left = x;
        if (x > right) right = x;
        if (y < top) top = y;
        bottom = y;
      }
    }
  }
  return right < 0 ? null : { left, top, width: right - left + 1, height: bottom - top + 1 };
}

/** What the person is told when a file cannot be used, or "" when it can. */
export function pictureProblem(file) {
  if (!file) return "Choose a picture.";
  if (!PICTURE_TYPES.includes(file.type)) return "Use a PNG, JPEG, WebP or GIF picture.";
  if (file.size > 15 * 1024 * 1024) return "That picture is very large. Choose one under 15 MB.";
  return "";
}

/**
 * Resize `file` to fit the box and to be under the size the server allows. A logo is kept as
 * a PNG (it may have a clear background); a promotion becomes a JPEG, tried at lower quality
 * and then smaller sizes until it fits. Resolves to the image data address.
 */
export async function resizePicture(file, { maxWidth, maxHeight, keepTransparency = false }) {
  const problem = pictureProblem(file);
  if (problem) throw new Error(problem);
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error("That picture could not be read. Try another file.");
  }
  try {
    let box = { maxWidth, maxHeight };
    for (let round = 0; round < 6; round += 1) {
      const { width, height } = fitWithin(bitmap.width, bitmap.height, box.maxWidth, box.maxHeight);
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext("2d");
      if (!keepTransparency) {
        context.fillStyle = "#fff";
        context.fillRect(0, 0, width, height);
      }
      context.drawImage(bitmap, 0, 0, width, height);
      if (keepTransparency) {
        // A logo: cut the clear margins off so it is centred by what it shows, not by its file.
        const box = opaqueBounds(context.getImageData(0, 0, width, height).data, width, height);
        if (box && (box.width < width || box.height < height)) {
          const cropped = document.createElement("canvas");
          cropped.width = box.width;
          cropped.height = box.height;
          cropped.getContext("2d").drawImage(canvas, box.left, box.top, box.width, box.height, 0, 0, box.width, box.height);
          const dataUrl = cropped.toDataURL("image/png");
          if (dataUrl.length <= MAX_IMAGE_CHARS) return dataUrl;
        }
      }
      const qualities = keepTransparency ? [undefined] : [0.85, 0.7, 0.55, 0.4];
      for (const quality of qualities) {
        const dataUrl = canvas.toDataURL(keepTransparency ? "image/png" : "image/jpeg", quality);
        if (dataUrl.length <= MAX_IMAGE_CHARS) return dataUrl;
      }
      box = { maxWidth: Math.round(box.maxWidth * 0.75), maxHeight: Math.round(box.maxHeight * 0.75) };
    }
  } finally {
    bitmap.close?.();
  }
  throw new Error("That picture is too detailed to shrink enough. Try a simpler one.");
}
