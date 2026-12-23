// The same rows render in the Quick Access panel (PanelSection) and on the
// full-screen page (Steam's settings sections), like Steam's own settings.
import { DialogControlsSection, DialogControlsSectionHeader, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { ComponentProps, ReactNode, createContext, useContext } from "react";

/** Around a game's main button, which gets the focus when the game opens on the page. */
export const PRIMARY_CLASS = "hdrdeck-primary";

export type Surface = "panel" | "page";
export const SurfaceContext = createContext<Surface>("panel");

export function useSurface(): Surface {
  return useContext(SurfaceContext);
}

export function Section({ title, children }: { title?: string; children?: ReactNode }) {
  if (useSurface() === "page") {
    return (
      <DialogControlsSection>
        {title && <DialogControlsSectionHeader>{title}</DialogControlsSectionHeader>}
        {children}
      </DialogControlsSection>
    );
  }
  return <PanelSection title={title}>{children}</PanelSection>;
}

export function Row({ children }: { children?: ReactNode }) {
  return useSurface() === "page" ? <>{children}</> : <PanelSectionRow>{children}</PanelSectionRow>;
}

/** A row to read. It takes the focus, so the D-pad stops at it and scrolls it into view. */
export function Info(props: Omit<ComponentProps<typeof Field>, "ref" | "focusable">) {
  return (
    <Row>
      <Field focusable {...props} />
    </Row>
  );
}
