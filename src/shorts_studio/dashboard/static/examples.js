// The owner's examples of a look, chosen, pasted or dropped. They are made smaller here, then sent with the form.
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

// The form that the owner is using, or the only one that is open.
function openBox(target) {
  const near = target?.closest?.(".improve")?.querySelector(".examples");
  if (near) return near;
  const open = [...examplesPage.querySelectorAll(".examples")].filter((box) => box.checkVisibility());
  return open.length === 1 ? open[0] : null;
}

const picturesIn = (transfer) => [...(transfer?.files ?? [])].filter((file) => file.type.startsWith("image/"));

document.addEventListener("paste", (event) => {
  const box = openBox(document.activeElement);
  const pictures = picturesIn(event.clipboardData);
  if (!box || !pictures.length) return;
  event.preventDefault();
  for (const file of pictures) addExample(box, file);
});

examplesPage.addEventListener("click", async (event) => {
  const button = event.target.closest(".examples .paste");
  if (!button) return;
  const box = button.closest(".examples");
  const problem = box.querySelector(".error");
  problem.textContent = "";
  try {
    let found = false;
    for (const item of await navigator.clipboard.read()) {
      const type = item.types.find((name) => name.startsWith("image/"));
      if (!type) continue;
      found = true;
      await addExample(box, await item.getType(type));
    }
    if (!found) problem.textContent = "There is no picture to paste. Copy one first, for example with a right click on it.";
  } catch {
    problem.textContent = "The browser did not allow it. Press Ctrl+V instead.";
  }
});

// Without this, a picture that is dropped beside the box would replace the page.
document.addEventListener("dragover", (event) => {
  if (openBox(event.target)) event.preventDefault();
});
document.addEventListener("drop", (event) => {
  const box = openBox(event.target);
  if (!box) return;
  event.preventDefault();
  for (const file of picturesIn(event.dataTransfer)) addExample(box, file);
});
