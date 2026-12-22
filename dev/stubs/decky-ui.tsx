// Plain-HTML stand-ins for the @decky/ui components the plugin uses, so the
// real UI code can run in an ordinary browser (see dev/README.md).
import { Children, ReactNode, cloneElement, forwardRef, isValidElement, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

export const staticClasses = { Title: "title" };
export const gamepadDialogClasses = { FieldDescription: "desc" };
export const gamepadTabbedPageClasses = { TabBadge: "tab-badge", TabCountBadge: "tab-count-badge" };

export const PanelSection = ({ title, children }: { title?: string; children?: ReactNode }) => (
  <section data-section={title}>
    {title && <h3>{title}</h3>}
    {children}
  </section>
);

export const PanelSectionRow = ({ children }: { children?: ReactNode }) => <div className="row">{children}</div>;

export const ButtonItem = ({ children, disabled, onClick, label, description }: any) => (
  <div className="item">
    {label && <label>{label}</label>}
    <button disabled={!!disabled} onClick={onClick}>
      {children}
    </button>
    {description && <div className="description">{description}</div>}
  </div>
);

export const ToggleField = ({ label, description, checked, disabled, onChange }: any) => (
  <div className="item toggle">
    <label>
      <input type="checkbox" checked={!!checked} disabled={!!disabled} onChange={(e) => onChange?.(e.target.checked)} />
      <span>{label}</span>
    </label>
    {description && <div className="description">{description}</div>}
  </div>
);

// Labels can be elements (an icon and the name); <option> only takes text.
const textOf = (node: any): string =>
  node == null || typeof node === "boolean"
    ? ""
    : typeof node === "string" || typeof node === "number"
      ? String(node)
      : Array.isArray(node)
        ? node.map(textOf).join("")
        : isValidElement(node)
          ? textOf((node.props as any).children)
          : "";
const hasIcon = (node: any): boolean =>
  isValidElement(node) &&
  (node.type === "img" || (typeof node.type !== "string" && (node.props as any).appid !== undefined) || Children.toArray((node.props as any).children).some(hasIcon));

export const DropdownItem = ({ label, description, rgOptions, selectedOption, strDefaultLabel, disabled, onChange, onMenuOpened, onMenuWillOpen }: any) => {
  // Focusing the <select> stands for opening Steam's menu (counted in window.__menuOpens).
  const showMenu = () => {
    (window as any).__menuOpens = ((window as any).__menuOpens ?? 0) + 1;
    onMenuOpened?.();
  };
  // Steam's dropdown supports groups ({ label, options }); flatten them for <select>.
  const flat: any[] = rgOptions.flatMap((o: any) => (o.options ? o.options.map((x: any) => ({ ...x, group: o.label })) : [o]));
  const index = flat.findIndex((o: any) => o.data === selectedOption);
  const groups: string[] = [...new Set<string>(flat.map((o: any) => o.group).filter(Boolean))];
  const opt = (o: any) => (
    <option key={flat.indexOf(o)} value={flat.indexOf(o)} data-icon={hasIcon(o.label) ? "1" : undefined}>
      {textOf(o.label)}
    </option>
  );
  return (
    <div className="item dropdown" data-dropdown={typeof label === "string" ? label : undefined}>
      <label>{label}</label>
      <select disabled={!!disabled} value={index} onFocus={() => (onMenuWillOpen ? onMenuWillOpen(showMenu) : showMenu())} onChange={(e) => onChange?.(flat[Number(e.target.value)])}>
        {index < 0 && <option value={-1}>{strDefaultLabel ?? ""}</option>}
        {flat.filter((o: any) => !o.group).map(opt)}
        {groups.map((g) => (
          <optgroup key={g} label={g}>
            {flat.filter((o: any) => o.group === g).map(opt)}
          </optgroup>
        ))}
      </select>
      {description && <div className="description">{description}</div>}
    </div>
  );
};

export const Field = ({ label, description, children, focusable, onActivate, childrenLayout, icon, className }: any) => (
  <div
    className={`item field${className ? ` ${className}` : ""}`}
    data-field={typeof label === "string" ? label : label?.props?.name}
    role={focusable ? "button" : undefined}
    tabIndex={focusable ? 0 : undefined}
    onClick={onActivate}
  >
    <div className="field-head">
      {icon && <span className="icon">{icon}</span>}
      <label>{label}</label>
      {childrenLayout !== "below" && <span className="value">{children}</span>}
    </div>
    {childrenLayout === "below" && <div className="below">{children}</div>}
    {description && <div className="description">{description}</div>}
  </div>
);

export const Spinner = () => <div className="spinner">loading…</div>;

export const ProgressBar = ({ nProgress, indeterminate }: any) => (
  <div className="progress" data-progress={indeterminate ? "indeterminate" : Math.round(nProgress ?? 0)}>
    <progress max={100} value={indeterminate ? undefined : nProgress} />
  </div>
);

export const ProgressBarWithInfo = ({ label, layout, nProgress, indeterminate, sOperationText }: any) => (
  <div className="progress" data-layout={layout ?? "inline"} data-progress={indeterminate ? "indeterminate" : Math.round(nProgress ?? 0)}>
    {label && <label>{label}</label>}
    <progress max={100} value={indeterminate ? undefined : nProgress} />
    <div className="description">{sOperationText}</div>
  </div>
);

export const ConfirmModal = ({
  strTitle,
  strDescription,
  strOKButtonText,
  strCancelButtonText,
  strMiddleButtonText,
  onOK,
  onCancel,
  onMiddleButton,
  closeModal,
}: any) => (
  <div className="modal" role="dialog">
    <h3>{strTitle}</h3>
    <p>{strDescription}</p>
    <button
      data-modal="cancel"
      onClick={() => {
        onCancel?.();
        closeModal?.();
      }}
    >
      {strCancelButtonText ?? "Cancel"}
    </button>
    {strMiddleButtonText && (
      <button
        data-modal="middle"
        onClick={() => {
          onMiddleButton?.();
          closeModal?.();
        }}
      >
        {strMiddleButtonText}
      </button>
    )}
    <button
      data-modal="ok"
      onClick={() => {
        onOK?.();
        closeModal?.();
      }}
    >
      {strOKButtonText ?? "OK"}
    </button>
  </div>
);

export function showModal(modal: ReactNode) {
  const host = document.createElement("div");
  host.className = "modal-backdrop";
  document.body.appendChild(host);
  const root = createRoot(host);
  const closeModal = () => {
    root.unmount();
    host.remove();
  };
  root.render(isValidElement(modal) ? cloneElement(modal as any, { closeModal }) : modal);
  return { Close: closeModal, Update: () => undefined };
}

export const Navigation = {
  // The harness (dev/entry.tsx) shows the registered route and closes the panel. Like Steam's
  // router it keeps a history: B (or NavigateBack) goes back one route, past the first closes.
  Navigate(route: string) {
    const w = window as any;
    if (w.__route) (w.__history ??= []).push(w.__route);
    w.__route = route;
    window.dispatchEvent(new Event("hdrdeck-navigate"));
  },
  NavigateBack() {
    const w = window as any;
    w.__route = (w.__history ?? []).pop() ?? null;
    window.dispatchEvent(new Event("hdrdeck-navigate"));
  },
  CloseSideMenus() {
    window.dispatchEvent(new Event("hdrdeck-close-qam"));
  },
  NavigateToExternalWeb(url: string) {
    (window as any).__navigated = url;
  },
};

// B (Escape here) goes to the closest Focusable with onCancelButton, like Steam's gamepad events.
export const Focusable = forwardRef<HTMLDivElement, any>(({ children, className, style, onCancelButton }, ref) => (
  <div
    ref={ref}
    className={className}
    style={style}
    onKeyDown={
      onCancelButton &&
      ((e: any) => {
        if (e.key !== "Escape") return;
        // Like Steam: B goes on to the next Focusable out unless a handler stops it.
        const evt = new CustomEvent("vgp_oncancel", { bubbles: true, cancelable: true });
        evt.stopPropagation = () => e.stopPropagation();
        // Steam sends it to the focused element.
        Object.defineProperty(evt, "target", { value: e.target });
        onCancelButton(evt);
      })
    }
  >
    {children}
  </div>
));

// Steam's settings sections, as used on full-screen pages.
export const DialogControlsSectionHeader = ({ children }: any) => <h3 className="section-header">{children}</h3>;
export const DialogControlsSection = ({ children }: any) => {
  const header: any = Children.toArray(children).find((c: any) => c?.type === DialogControlsSectionHeader);
  return (
    <section className="dialog-section" data-section={header ? String(header.props.children) : undefined}>
      {children}
    </section>
  );
};

// Steam's settings layout: a list of categories on the left, the chosen one on the right.
// Like Steam's: route-driven. The page whose route matches the current location is shown (the
// first one otherwise), and a press replaces the location with the page's route. A page without
// a route cannot be selected.
export const SidebarNavigation = ({ title, showTitle, pages }: any) => {
  const visible = pages.filter((p: any) => p !== "separator" && p.visible !== false);
  const location: string = (window as any).__route ?? "";
  const current = Math.max(0, visible.findIndex((p: any) => p.route && location.startsWith(p.route)));
  const setCurrent = (i: number) => {
    if (visible[i].route) routerHistory.replace(visible[i].route);
  };
  const page = visible[Math.min(current, visible.length - 1)];
  return (
    <div className="sidebar-nav">
      <nav>
        {showTitle && title && <h2>{title}</h2>}
        {visible.map((p: any, i: number) => (
          <button key={p.identifier ?? i} data-tab={p.identifier} aria-pressed={i === current} onClick={() => setCurrent(i)}>
            {p.icon} {p.title}
          </button>
        ))}
      </nav>
      <div className="sidebar-page" data-page={page?.identifier}>
        {page?.content}
      </div>
    </div>
  );
};

export const Router = {
  get MainRunningApp() {
    return (window as any).__runningApp;
  },
};

// Steam's dialog building blocks (used by custom modals).
export const ModalRoot = ({ children, onCancel, closeModal }: any) => {
  // Steam moves the focus into a dialog when it opens.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const first = box.current?.querySelector<HTMLElement>('input, button:not([hidden]), [tabindex="0"]');
    first?.focus();
  }, []);
  return (
  <div
    ref={box}
    className="modal"
    role="dialog"
    // Like Steam: B closes the dialog and goes no further.
    onKeyDown={(e) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      closeModal?.();
      onCancel?.();
    }}
  >
    {children}
    <button
      data-modal="dismiss"
      hidden
      onClick={() => {
        closeModal?.();
        onCancel?.();
      }}
    />
  </div>
  );
};
export const DialogHeader = ({ children }: any) => <h3>{children}</h3>;
export const DialogBody = ({ children }: any) => <div className="dialog-body">{children}</div>;
export const DialogBodyText = ({ children }: any) => <p>{children}</p>;
export const DialogFooter = ({ children }: any) => <div className="dialog-footer">{children}</div>;
export const DialogButton = ({ children, onClick, disabled }: any) => (
  <button disabled={!!disabled} onClick={onClick}>
    {children}
  </button>
);
export const DialogButtonPrimary = DialogButton;
export const DialogButtonSecondary = DialogButton;

// The current route's parameters, from the registered pattern that matches it (dev/entry.tsx).
export function useParams<T>(): T {
  const w = window as any;
  return (w.__params ?? {}) as T;
}

// Steam's router history, as Decky finds it (findModuleExport(e => e.m_history)).
const routerHistory = {
  get location() {
    return { pathname: (window as any).__route ?? "" };
  },
  replace(path: string) {
    (window as any).__route = path;
    window.dispatchEvent(new Event("hdrdeck-navigate"));
  },
};
// window.__decky4: like Decky 4, where only findVar finds it. "none": nothing does.
export function findModuleExport(filter: (e: any) => boolean): any {
  return (window as any).__decky4 ? undefined : findVar(filter);
}
export function findVar(filter: (e: any) => boolean): any {
  if ((window as any).__decky4 === "none") return undefined;
  const candidate = { m_history: routerHistory };
  return filter(candidate) ? candidate : undefined;
}
