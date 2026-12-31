import "@fontsource/anton/latin-400.css";
import "@fontsource/anton/latin-ext-400.css";
import "@fontsource/baloo-2/latin-600.css";
import "@fontsource/baloo-2/latin-800.css";
import "@fontsource/baloo-2/latin-ext-600.css";
import "@fontsource/baloo-2/latin-ext-800.css";
import "@fontsource/bitter/latin-500.css";
import "@fontsource/bitter/latin-800.css";
import "@fontsource/bitter/latin-ext-500.css";
import "@fontsource/bitter/latin-ext-800.css";
import "@fontsource/montserrat/latin-500.css";
import "@fontsource/montserrat/latin-800.css";
import "@fontsource/montserrat/latin-ext-500.css";
import "@fontsource/montserrat/latin-ext-800.css";

/** The fonts that every video may use. They are files of the app: nothing is downloaded. */
export const FONTS = {
  /** Tall, narrow and heavy: urgent. Weight 400 only. */
  poster: "'Anton', 'Arial', sans-serif",
  /** Round and friendly. Weights 600 and 800. */
  round: "'Baloo 2', 'Arial', sans-serif",
  /** Sturdy letters with feet, like a printed book. Weights 500 and 800. */
  book: "'Bitter', 'Georgia', serif",
  /** Clear and modern. Weights 500 and 800. */
  plain: "'Montserrat', 'Arial', sans-serif",
} as const;

const USED = [
  "400 40px 'Anton'",
  "600 40px 'Baloo 2'",
  "800 40px 'Baloo 2'",
  "500 40px 'Bitter'",
  "800 40px 'Bitter'",
  "500 40px 'Montserrat'",
  "800 40px 'Montserrat'",
];

/** The second text has letters of the other files, such as those of Polish names. */
export const loadFonts = async (): Promise<void> => {
  const loaded = await Promise.all(USED.map((font) => document.fonts.load(font, "Aaéő")));
  if (loaded.some((faces) => faces.length === 0)) {
    throw new Error("A font of the kit is missing");
  }
};
