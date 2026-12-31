import type { CSSProperties, ReactNode } from "react";
import type { Role } from "./texts";

/**
 * Holds one whole text of the video, so that the app can check it. All its words, in their order,
 * and nothing else go inside. A word may have a span of its own.
 */
export const Text = ({
  role,
  style,
  children,
}: {
  role: Role;
  style?: CSSProperties;
  children: ReactNode;
}) => (
  <div data-text={role} style={style}>
    {children}
  </div>
);
