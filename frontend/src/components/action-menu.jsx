"use client";

import { Menu } from "@base-ui/react/menu";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "cn";

const ITEM =
  "flex min-h-9 w-full cursor-pointer select-none items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm outline-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground pointer-coarse:min-h-11";

/**
 * One button that opens a short list of actions, in place of a row of buttons.
 *
 * items: [{ label, icon?, onClick? | href?, disabled?, separatorBefore?, group? }]. `group` is a
 * small heading shown above the first item that carries it ("Excel", "CSV").
 * Keyboard: Enter / Space / arrows open it, arrows move, Esc closes and returns focus to the button.
 */
export function ActionMenu({ label, ariaLabel, icon: Icon, items, variant = "outline", size = "default", align = "end", className, chevron = true, disabled }) {
  // A group heading shows above the first item of each run of items that share a group.
  const shown = items.filter(Boolean).map((item, i, all) => ({ ...item, heading: item.group && item.group !== all[i - 1]?.group ? item.group : null }));
  // Inside a modal <dialog> (which sits in the browser's top layer) the list must be drawn inside
  // that dialog, or it would appear behind it.
  const trigger = useRef(null);
  const [container, setContainer] = useState(null);
  return (
    <Menu.Root onOpenChange={(open) => open && setContainer(trigger.current?.closest("dialog") ?? null)}>
      <Menu.Trigger ref={trigger} disabled={disabled} aria-label={ariaLabel} className={cn(buttonVariants({ variant, size }), className)}>
        {Icon && <Icon aria-hidden="true" />}
        {label}
        {chevron && <ChevronDown aria-hidden="true" className="opacity-60" />}
      </Menu.Trigger>
      <Menu.Portal container={container ?? undefined}>
        <Menu.Positioner positionMethod="fixed" sideOffset={6} align={align} className="z-50 outline-none">
          <Menu.Popup className="min-w-48 origin-[var(--transform-origin)] rounded-xl border bg-popover p-1 text-popover-foreground shadow-lift outline-none transition-[opacity,transform] data-[ending-style]:scale-95 data-[ending-style]:opacity-0 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 motion-reduce:transition-none">
            {shown.map((item) => {
              const ItemIcon = item.icon;
              const inside = (
                <>
                  {ItemIcon && <ItemIcon aria-hidden="true" className="size-4 text-muted-foreground" />}
                  {item.label}
                </>
              );
              return (
                <div key={`${item.group ?? ""}/${item.label}`}>
                  {item.separatorBefore && <Menu.Separator className="mx-1 my-1 h-px bg-border" />}
                  {item.heading && <div className="px-2.5 pb-0.5 pt-1.5 text-xs font-medium text-muted-foreground">{item.heading}</div>}
                  {item.href ? (
                    <Menu.LinkItem render={<Link href={item.href} />} className={ITEM}>
                      {inside}
                    </Menu.LinkItem>
                  ) : (
                    <Menu.Item className={ITEM} disabled={item.disabled} onClick={item.onClick}>
                      {inside}
                    </Menu.Item>
                  )}
                </div>
              );
            })}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
