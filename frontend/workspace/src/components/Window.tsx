import { useId, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

export function Window({
  title, icon: Icon, action, children, className,
}: {
  title: string;
  icon: LucideIcon;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const id = useId();
  return (
    <section className={cn("workspace-window", className)} aria-labelledby={id}>
      <header className="window-bar">
        <span className="window-icon"><Icon size={17} aria-hidden="true" /></span>
        <h2 id={id}>{title}</h2>
        {action && <div className="window-action">{action}</div>}
      </header>
      {children}
    </section>
  );
}
