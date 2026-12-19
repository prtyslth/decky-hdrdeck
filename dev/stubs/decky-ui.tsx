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
  const index = rgOptions.findIndex((o: any) => o.data === selectedOption);
  return (
    <div className="item dropdown" data-dropdown={typeof label === "string" ? label : undefined}>
      <label>{label}</label>
      <select disabled={!!disabled} value={index} onChange={(e) => onChange?.(rgOptions[Number(e.target.value)])}>
        {index < 0 && <option value={-1}>{strDefaultLabel ?? ""}</option>}
        {rgOptions.map((o: any, i: number) => (
          <option key={i} value={i}>
            {o.label}
          </option>
        ))}
      </select>
      {description && <div className="description">{description}</div>}
    </div>
  );
};

export const Field = ({ label, description, children }: any) => (
  <div className="item field" data-field={typeof label === "string" ? label : undefined}>
    <div className="field-head">
      <label>{label}</label>
      <span className="value">{children}</span>
    </div>
    {description && <div className="description">{description}</div>}
  </div>
);

export const Spinner = () => <div className="spinner">loading…</div>;

export const ProgressBarWithInfo = ({ nProgress, indeterminate, sOperationText }: any) => (
  <div className="progress" data-progress={indeterminate ? "indeterminate" : Math.round(nProgress ?? 0)}>
    <progress max={100} value={indeterminate ? undefined : nProgress} />
    <div className="description">{sOperationText}</div>
  </div>
);

export const ConfirmModal = ({ strTitle, strDescription, strOKButtonText, strCancelButtonText, onOK, onCancel, closeModal }: any) => (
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
