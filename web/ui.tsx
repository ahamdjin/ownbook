import React, { useLayoutEffect, useRef, useState } from "react";
import { Tabs as TwentyTabs } from "twenty-ui/primitives/navigation";
import { Dropdown } from "twenty-ui/components/navigation";
import { IconChevronDown, IconX } from "twenty-ui/icon";
import { Button, ButtonGroup, Select } from "twenty-ui/primitives/input";
export { Dropdown };
export { Card } from "twenty-ui/primitives/surfaces";
export { Section } from "twenty-ui/components/layout";
export { Chip } from "twenty-ui/primitives/data-display";
export { LightButton } from "twenty-ui/components/input";
export { ListItem } from "twenty-ui/primitives/navigation";
export { Checkbox, InputGroup, Switch, Input as TextField } from "twenty-ui/primitives/input";

export function Action({
  className,
  type,
  onClick,
  ...rest
}: React.ComponentProps<"button">) {
  const classes = new Set(className?.split(/\s+/));
  const variant = classes.has("primary")
    ? "solid"
    : classes.has("outline")
      ? "outline"
      : classes.has("link")
        ? "link"
        : "ghost";
  return (
    <Button
      {...rest}
      className={className}
      type={type ?? (onClick ? "button" : "submit")}
      onClick={onClick}
      variant={variant}
      color={variant === "solid" ? "accent" : "neutral"}
      size="md"
    />
  );
}

// Finance forms store string keys, including numeric account IDs. Keep that
// contract at the boundary to Twenty's controlled select and its portal.
export function Picker({
  children,
  value,
  onChange,
  required,
  disabled,
  "aria-label": label,
  ...rest
}: any) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [container, setContainer] = useState<HTMLDialogElement>();
  useLayoutEffect(() => {
    setContainer(trigger.current?.closest("dialog") ?? undefined);
  }, []);
  // The trigger needs a flat list of actual values. Keep group labels in the
  // popup only, so choosing an account always submits its numeric ID.
  type Item = { value: string; label: string; disabled: boolean };
  const options: Item[] = [];
  function renderChoices(
    nodes: React.ReactNode,
    groupDisabled = false,
  ): React.ReactNode {
    return React.Children.map(nodes, (node) => {
      if (!React.isValidElement(node)) return null;
      const props = node.props as React.ComponentProps<"option">;
      if (node.type === "optgroup") {
        return (
          <Select.Group>
            <Select.GroupLabel>{props.label}</Select.GroupLabel>
            {renderChoices(props.children, groupDisabled || !!props.disabled)}
          </Select.Group>
        );
      }
      if (node.type !== "option") return null;
      const label = React.Children.toArray(props.children).join("");
      const value = String(props.value ?? label);
      const disabled = groupDisabled || !!props.disabled;
      options.push({ value, label, disabled });
      return (
        <Select.Item value={value} disabled={disabled}>
          <Select.ItemText>{label}</Select.ItemText>
          <Select.ItemIndicator />
        </Select.Item>
      );
    });
  }
  const choices = renderChoices(children);
  const [local, setLocal] = useState(options[0]?.value ?? "");
  const selected = String(value ?? local);
  return (
    <Select.Root
      items={options}
      value={selected}
      required={required}
      disabled={disabled}
      onValueChange={(next) => {
        if (next !== null) {
          setLocal(next);
          onChange?.({ target: { value: next } });
        }
      }}
    >
      <Select.Trigger
        {...rest}
        aria-label={label}
        ref={trigger}
        className="ledger-picker"
        size="md"
      >
        <Select.Value />
        <Select.Icon />
      </Select.Trigger>
      <Select.Portal container={container}>
        <Select.Positioner
          sideOffset={4}
          align="start"
          alignItemWithTrigger={false}
        >
          <Select.Popup className="ledger-choices">{choices}</Select.Popup>
        </Select.Positioner>
      </Select.Portal>
    </Select.Root>
  );
}

export function Tabs({
  items,
  tab,
  set,
}: {
  items: string[];
  tab: string;
  set: (value: string) => void;
}) {
  return (
    <TwentyTabs.Root
      className="ledger-tabs"
      value={tab}
      onValueChange={(value) => set(String(value))}
    >
      <TwentyTabs.List aria-label="View">
        {items.map((k) => (
          <TwentyTabs.Tab key={k} value={k}>
            {k}
          </TwentyTabs.Tab>
        ))}
        <TwentyTabs.Indicator />
      </TwentyTabs.List>
    </TwentyTabs.Root>
  );
}

// Rows, sortable headings and Twenty render slots supply their own layout.
// Forward the ref and native props, and never submit a surrounding form.
export function InlineAction({ type = "button", ...props }: React.ComponentPropsWithRef<"button">) {
  return <button type={type} data-ownbook-inline="" {...props} />;
}

type Choice = { label: string; onClick: () => void };
export function SplitAction({ label, onClick, menuLabel, options }: Choice & {
  menuLabel: string;
  options: Choice[];
}) {
  return (
    <ButtonGroup className="document-actions" size="md" variant="solid" color="accent">
      <Button type="button" onClick={onClick}>{label}</Button>
      <Dropdown.Root type="menu">
        <Dropdown.Trigger render={
          <Button type="button" aria-label={menuLabel}><IconChevronDown /></Button>
        } />
        <Dropdown.Content align="end" width={182} sideOffset={5} aria-label={menuLabel}>
          {options.map(item => (
            <Dropdown.ActionItem key={item.label} onClick={item.onClick}>
              {item.label}
            </Dropdown.ActionItem>
          ))}
        </Dropdown.Content>
      </Dropdown.Root>
    </ButtonGroup>
  );
}

// Keep focus, Escape and teardown consistent. Each form owns its dirty/busy checks.
export function Modal({ dismiss, ...props }: React.ComponentProps<"dialog"> & { dismiss: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  React.useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog {...props} ref={ref} onCancel={event => {
      event.preventDefault();
      dismiss();
    }} />
  );
}

export function Dialog({ title, close, children, error, busy, status }: any) {
  return (
    <Modal className={title === "Create" ? "action-menu" : ""} aria-label={title} dismiss={close}>
      <div className="dialogTitle">
        <h2>{title}</h2>
        <Action aria-label="Close" disabled={busy} onClick={close}>
          <IconX />
        </Action>
      </div>
      {children}
      {error && <div role="alert">{error}</div>}
      {busy && <div role="status" className="loading">{status || "Saving…"}</div>}
    </Modal>
  );
}
