// The owner's examples of a look, chosen or pasted. They are made smaller here, then sent with the form.
const LONGEST_SIDE = 1280; // pixels: enough to see a look
const examplesPage = document.getElementById("page");

async function addExample(box, file) {
  const list = box.querySelector("ul");
  const problem = box.querySelector(".error");
  problem.textContent = "";
  if (list.children.length >= Number(box.dataset.most)) {
    problem.textContent = `At most ${box.dataset.most} pictures. Remove one first.`;
    return;
  }
  const item = document.createElement("li");
  list.append(item); // at once, so that pictures chosen together are counted
  try {
    const picture = await createImageBitmap(file);
    const smaller = Math.min(1, LONGEST_SIDE / Math.max(picture.width, picture.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(picture.width * smaller));
    canvas.height = Math.max(1, Math.round(picture.height * smaller));
    const drawing = canvas.getContext("2d");
    drawing.fillStyle = "white"; // a JPEG has no transparent parts
    drawing.fillRect(0, 0, canvas.width, canvas.height);
    drawing.drawImage(picture, 0, 0, canvas.width, canvas.height);
    // A text field, and not a hidden one: refresh.js then sees that the form is in use.
    const data = document.createElement("textarea");
    data.name = "example";
    data.hidden = true;
    data.value = canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "quiet";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => item.remove());
    item.append(canvas, data, remove);
  } catch {
    item.remove();
    problem.textContent = `${file.name || "This file"} is not a picture that the browser can read.`;
  }
}

examplesPage.addEventListener("change", (event) => {
  const box = event.target.closest(".examples");
  if (!box || event.target.type !== "file") return;
  for (const file of event.target.files) addExample(box, file);
  event.target.value = ""; // the same file can be chosen again after it was removed
});

document.addEventListener("paste", (event) => {
  const box = document.activeElement?.closest(".improve")?.querySelector(".examples");
  const pictures = [...(event.clipboardData?.files ?? [])].filter((file) => file.type.startsWith("image/"));
  if (!box || !pictures.length) return;
  event.preventDefault();
  for (const file of pictures) addExample(box, file);
});
