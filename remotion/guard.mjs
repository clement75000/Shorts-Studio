/**
 * Reads the code of a design before it runs, and refuses what a design never needs.
 *
 * It makes accidents and simple tricks impossible, but it is not a perfect wall. The page that
 * runs the code also has a security policy, see render.mjs.
 */

import { parse } from "@babel/parser";
import * as traversing from "@babel/traverse";

const traverse = traversing.default?.default ?? traversing.default ?? traversing.traverse;

const LONGEST = 60_000; // characters
const IMPORTS = {
  react: ["Fragment", "useMemo", "CSSProperties", "ReactNode", "FC"],
  remotion: [
    ...["AbsoluteFill", "Sequence", "Series", "Easing", "interpolate", "interpolateColors"],
    ...["measureSpring", "random", "spring", "useCurrentFrame", "useVideoConfig"],
  ],
  "@remotion/layout-utils": ["fillTextBox", "fitText", "fitTextOnNLines", "measureText"],
  "@remotion/rough-notation": [
    ...["Box", "Bracket", "Circle", "CrossedOff", "Highlight", "StrikeThrough", "Underline"],
  ],
  "texts-kit": null, // everything
};
const GLOBALS = new Set([
  ...["Array", "Boolean", "Infinity", "JSON", "Map", "Math", "NaN", "Number", "Object", "Set"],
  ...["String", "isFinite", "isNaN", "parseFloat", "parseInt", "undefined"],
  // Only types
  ...["Exclude", "Extract", "NonNullable", "Omit", "Parameters", "Partial", "Pick", "Readonly"],
  ...["ReadonlyArray", "Record", "Required", "ReturnType", "const"],
]);
const TAGS = new Set([
  ...["b", "br", "div", "em", "i", "p", "section", "span", "strong"],
  ...["circle", "clipPath", "defs", "ellipse", "g", "line", "linearGradient", "mask", "path"],
  ...["pattern", "polygon", "polyline", "radialGradient", "rect", "stop", "svg"],
  ...["feBlend", "feColorMatrix", "feComposite", "feDisplacementMap", "feFlood"],
  ...["feGaussianBlur", "feMerge", "feMergeNode", "feMorphology", "feOffset", "feTurbulence"],
  "filter",
]);
const MEMBERS = new Set(["constructor", "prototype", "__proto__", "createElement", "cloneElement"]);
const ATTRIBUTES = /^(on[A-Z].*|dangerouslySetInnerHTML|ref|src|srcSet|srcDoc|href|xlinkHref|id)$/;
const STYLES = /^(animation|transition)([A-Z].*)?$/;

/** The reasons why this code may not run, in plain words. Empty if it may. */
export const refusals = (code) => {
  if (code.length > LONGEST) {
    return [`The code has ${code.length} characters; at most ${LONGEST} are allowed.`];
  }
  let tree;
  try {
    tree = parse(code, { sourceType: "module", plugins: ["typescript", "jsx"] });
  } catch (error) {
    return [`The code cannot be read: ${error.message}`];
  }
  const found = new Set();
  const refuse = (path, text) => {
    const line = (path.node ?? path).loc?.start.line;
    found.add(line ? `Line ${line}: ${text}` : text);
  };
  for (const comment of tree.comments ?? []) {
    if (/@jsx|webpack|#\s*sourceMappingURL/.test(comment.value)) {
      refuse(comment, "this comment gives orders to the tools. Remove it.");
    }
  }
  let hasDesign = false;
  traverse(tree, {
    Program(path) {
      for (const [name, node] of Object.entries(path.scope.globals)) {
        if (!GLOBALS.has(name)) {
          refuse(node, `"${name}" is not available to a design.`);
        }
      }
    },
    ImportDeclaration(path) {
      const from = path.node.source.value;
      if (!Object.hasOwn(IMPORTS, from)) {
        refuse(path, `"${from}" cannot be imported. Use: ${Object.keys(IMPORTS).join(", ")}.`);
        return;
      }
      for (const one of path.node.specifiers) {
        const name = one.type === "ImportSpecifier" ? (one.imported.name ?? one.imported.value) : "";
        if (!name) {
          refuse(path, `import names from "${from}" in braces.`);
        } else if (IMPORTS[from] && !IMPORTS[from].includes(name)) {
          refuse(path, `"${name}" of "${from}" is not available to a design.`);
        }
      }
    },
    "ImportExpression|Import|TSImportEqualsDeclaration|TSExternalModuleReference"(path) {
      refuse(path, "a design imports only at the top of the file.");
    },
    MetaProperty(path) {
      refuse(path, "import.meta is not available to a design.");
    },
    "ExportNamedDeclaration|ExportAllDeclaration"(path) {
      if (path.node.source) {
        refuse(path, "a design exports nothing from other files.");
      }
    },
    ExportDefaultDeclaration() {
      hasDesign = true;
    },
    "MemberExpression|OptionalMemberExpression"(path) {
      const { object, property, computed } = path.node;
      const name = computed ? property.value : property.name;
      if (MEMBERS.has(name)) {
        refuse(path, `".${name}" is not available to a design.`);
      }
      if (object.name === "Math" && (name === "random" || (computed && name === undefined))) {
        refuse(path, "Math.random gives another picture each time. Use random() of remotion.");
      }
    },
    "WhileStatement|DoWhileStatement"(path) {
      refuse(path, "use for...of, map or a counted for in place of while.");
    },
    "StringLiteral|TemplateElement|DirectiveLiteral"(path) {
      const { value } = path.node;
      const text = typeof value === "string" ? value : (value.cooked ?? "");
      if (/url\s*\(\s*['"]?(?!\s*['"]?#)|https?:|wss?:|data:|javascript:|@import/i.test(text)) {
        refuse(path, "a design uses no address and no file.");
      }
      if (MEMBERS.has(text)) {
        refuse(path, `"${text}" is not available to a design.`);
      }
    },
    JSXText(path) {
      if (path.node.value.trim()) {
        refuse(path, `"${path.node.value.trim()}" is written in the code. Show only given texts.`);
      }
    },
    JSXOpeningElement(path) {
      const { name } = path.node;
      if (name.type === "JSXIdentifier" && /^[a-z]/.test(name.name) && !TAGS.has(name.name)) {
        refuse(path, `<${name.name}> is not available to a design.`);
      }
      if (name.type === "JSXNamespacedName") {
        refuse(path, "names with a colon are not available to a design.");
      }
    },
    JSXSpreadAttribute(path) {
      refuse(path, "write each attribute in place of {...}.");
    },
    JSXAttribute(path) {
      const { name, value } = path.node;
      const own = path.parent.name.name ?? "";
      const label = name.name?.name ?? name.name;
      // Masks, gradients and filters of a drawing need names.
      if (label === "id" && TAGS.has(own) && value?.type === "StringLiteral") {
        if (/^texts-/.test(value.value)) {
          refuse(path, 'an id may not start with "texts-".');
        }
      } else if (/^[a-z]/.test(own) && ATTRIBUTES.test(label)) {
        refuse(path, `the attribute "${label}" is not available to a design.`);
      } else if (String(label).startsWith("data-")) {
        refuse(path, "use <Text> of the kit in place of data attributes.");
      }
    },
    ObjectProperty(path) {
      const key = path.node.key.name ?? path.node.key.value;
      if (STYLES.test(key)) {
        refuse(path, `"${key}" does not work in a video. Use useCurrentFrame and interpolate.`);
      }
      if (key === "dangerouslySetInnerHTML" || MEMBERS.has(key)) {
        refuse(path, `"${key}" is not available to a design.`);
      }
    },
  });
  if (!hasDesign) {
    found.add("The design must be the default export of the file.");
  }
  return [...found];
};
