import { Field, PanelSectionRow } from "@decky/ui";
import { ReactNode, useState } from "react";
import { FaChevronDown, FaChevronRight } from "react-icons/fa";

// Steam re-creates the Quick Access panel when a dropdown opens or the menu is
// reopened, so which sections are open is remembered outside the component.
const openSections = new Map<string, boolean>();

interface Props {
  /** Remembers the open state; unique per section. */
  id: string;
  label: string;
  description?: string;
  defaultOpen?: boolean;
  children: ReactNode;
}

/** A row that shows or hides the rows below it, built from Steam's own Field. */
export function Collapsible({ id, label, description, defaultOpen = false, children }: Props) {
  const [open, setOpenState] = useState(openSections.get(id) ?? defaultOpen);
  const toggle = () => {
    openSections.set(id, !open);
    setOpenState(!open);
  };
  return (
    <>
      <PanelSectionRow>
        <Field
          label={label}
          description={description}
          focusable
          highlightOnFocus
          onActivate={toggle}
          childrenContainerWidth="min"
        >
          {open ? <FaChevronDown /> : <FaChevronRight />}
        </Field>
      </PanelSectionRow>
      {open && children}
    </>
  );
}
