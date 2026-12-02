import { useState, type ReactNode } from "react";
import { Menu } from "lucide-react";
import { Link } from "react-router-dom";
import { WorkspaceSidebar } from "./WorkspaceSidebar";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

export function WorkspaceNavigation({ history }: { history?: ReactNode } = {}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="workspace-navigation shrink-0">
      <div className="hidden h-full md:block">
        <WorkspaceSidebar history={history} />
      </div>
      <div className="flex h-14 items-center gap-3 border-b border-border bg-sidebar px-3 text-sidebar-foreground md:hidden">
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger render={<Button type="button" variant="ghost" size="icon" aria-label="Open navigation" className="size-10" />}>
            <Menu aria-hidden="true" className="size-5" />
          </DialogTrigger>
          <DialogContent showCloseButton={false} className="inset-y-0 left-0 flex h-dvh w-60 max-w-none translate-x-0 translate-y-0 flex-col gap-0 rounded-none bg-sidebar p-0 text-sidebar-foreground sm:max-w-none">
            <DialogTitle className="sr-only">Workspace navigation</DialogTitle>
            <DialogClose render={<Button type="button" variant="ghost" className="m-2 self-start" />}>Close navigation</DialogClose>
            <div className="min-h-0 flex-1"><WorkspaceSidebar history={history} onNavigate={() => setOpen(false)} /></div>
          </DialogContent>
        </Dialog>
        <Link to="/campaigns" className="rounded-sm text-sm font-semibold focus-visible:outline-2">Law Delegation</Link>
      </div>
    </div>
  );
}
