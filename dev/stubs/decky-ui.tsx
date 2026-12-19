// Plain-HTML stand-ins for the @decky/ui components the plugin uses, so the
// real UI code can run in an ordinary browser (see dev/README.md).
import { ReactNode, cloneElement, isValidElement } from "react";
import { createRoot } from "react-dom/client";

export const staticClasses = { Title: "title" };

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

export const DropdownItem = ({ label, description, rgOptions, selectedOption, strDefaultLabel, disabled, onChange }: any) => {
  // Steam's dropdown supports groups ({ label, options }); flatten them for <select>.
  const flat: any[] = rgOptions.flatMap((o: any) => (o.options ? o.options.map((x: any) => ({ ...x, group: o.label })) : [o]));
  const index = flat.findIndex((o: any) => o.data === selectedOption);
  const groups: string[] = [...new Set<string>(flat.map((o: any) => o.group).filter(Boolean))];
  const opt = (o: any) => (
    <option key={flat.indexOf(o)} value={flat.indexOf(o)}>
      {o.label}
    </option>
  );
  return (
    <div className="item dropdown" data-dropdown={typeof label === "string" ? label : undefined}>
      <label>{label}</label>
      <select disabled={!!disabled} value={index} onChange={(e) => onChange?.(flat[Number(e.target.value)])}>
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

export const Field = ({ label, description, children, focusable, onActivate, childrenLayout }: any) => (
  <div
    className="item field"
    data-field={typeof label === "string" ? label : undefined}
    role={focusable ? "button" : undefined}
    tabIndex={focusable ? 0 : undefined}
    onClick={onActivate}
  >
    <div className="field-head">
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
  CloseSideMenus() {},
  NavigateToExternalWeb(url: string) {
    (window as any).__navigated = url;
  },
};

export const Router = {
  get MainRunningApp() {
    return (window as any).__runningApp;
  },
};

// Steam's dialog building blocks (used by custom modals).
export const ModalRoot = ({ children, onCancel, closeModal }: any) => (
  <div className="modal" role="dialog">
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
