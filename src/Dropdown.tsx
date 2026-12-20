import { DropdownItem, DropdownItemProps, Focusable } from "@decky/ui";
import { useRef } from "react";

/**
 * A DropdownItem whose menu closes on B without B also reaching the panel around it.
 *
 * Steam closes the menu on B, but the same press then travels on to Decky's plugin view, which
 * leaves the plugin (and on the full page to the game view, which goes back to the list). This
 * swallows the B that closes the open menu. Other B presses go back as usual.
 */
export function Dropdown(props: DropdownItemProps) {
  const box = useRef<HTMLDivElement>(null);
  const open = useRef(false);
  return (
    <Focusable
      ref={box}
      onCancelButton={(evt) => {
        // A press from the menu (or a submenu of it) comes from outside this element: the menu is
        // a popup. The flag covers the press that closes the menu in case Steam sends it from the
        // dropdown itself. Picking an option clears the flag too.
        const target = evt.target as Node | null;
        const fromHere = !!target && typeof target.nodeType === "number" && !!box.current?.contains(target);
        const swallow = open.current || !fromHere;
        open.current = false;
        if (swallow) evt.stopPropagation();
      }}
    >
      <DropdownItem
        {...props}
        onMenuOpened={() => {
          open.current = true;
          props.onMenuOpened?.();
        }}
        onChange={(o) => {
          open.current = false;
          props.onChange?.(o);
        }}
      />
    </Focusable>
  );
}
