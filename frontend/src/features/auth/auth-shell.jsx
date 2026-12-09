import { BrandMark } from "@/components/brand-mark";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export function AuthShell({ title, description, children, footer }) {
  return (
    <main className="grid flex-1 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <section
        aria-hidden="true"
        className="relative hidden overflow-hidden bg-sidebar p-12 text-sidebar-foreground lg:flex lg:flex-col"
      >
        <div className="flex items-center gap-3">
          <BrandMark className="size-10" />
          <span className="font-heading text-lg font-semibold tracking-tight">Alfa Calix POS</span>
        </div>
        <div className="relative z-10 mt-auto max-w-sm">
          <p className="font-heading text-4xl leading-[1.08] font-semibold tracking-tight text-balance">
            Keeps selling when the internet drops.
          </p>
          <p className="mt-4 text-sidebar-muted">
            Sales, stock and cash stay on this device and are sent the moment you are back online.
          </p>
        </div>
        <svg
          viewBox="0 0 200 200"
          className="pointer-events-none absolute -top-16 -right-24 size-[30rem] text-sidebar-primary/15"
          fill="none"
          stroke="currentColor"
          strokeWidth="1"
        >
          {[30, 50, 70, 90].map((r) => (
            <circle key={r} cx="100" cy="100" r={r} />
          ))}
        </svg>
      </section>

      <div className="flex items-center justify-center p-4 sm:p-8">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center justify-center gap-2.5 lg:hidden">
            <BrandMark />
            <span className="font-heading text-lg font-semibold tracking-tight">Alfa Calix POS</span>
          </div>
          <Card className="shadow-lift">
            <CardHeader>
              <CardTitle className="text-2xl">{title}</CardTitle>
              {description && <CardDescription>{description}</CardDescription>}
            </CardHeader>
            <CardContent>{children}</CardContent>
            {footer && <CardFooter className="justify-center text-sm text-muted-foreground">{footer}</CardFooter>}
          </Card>
        </div>
      </div>
    </main>
  );
}
