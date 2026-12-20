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
  const open = useRef(false);
  return (
    <Focusable
      onCancelButton={(evt) => {
        // Not evt.target: the menu is a separate popup, so where the press seems to come from
        // is not reliable. Picking an option clears the flag too.
        if (!open.current) return;
        open.current = false;
        evt.stopPropagation();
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
