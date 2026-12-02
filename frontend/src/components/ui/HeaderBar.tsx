import { useState } from "react";
import { LogOut, User as UserIcon } from "lucide-react";
import { useAuthContext } from "@/context/AuthContext";
import { CiteUsModal } from "@/components/ui/CiteUsModal";
import { AccountSettingsModal } from "@/components/ui/AccountSettingsModal";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

export function HeaderBar({ title, description }: { title?: string; description?: string }) {
  const { user, signOut } = useAuthContext();
  const [citeModalOpen, setCiteModalOpen] = useState(false);
  const [accountModalOpen, setAccountModalOpen] = useState(false);

  return (
    <>
      <header className="sticky top-0 z-20 shrink-0 border-b border-border bg-background">
        <div className="mx-auto flex max-w-6xl flex-wrap items-start justify-between gap-4 px-4 py-4 sm:px-8">
          {title ? (
            <div>
              <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h1>
              {description && <p className="mt-1.5 max-w-lg text-sm text-muted-foreground">{description}</p>}
            </div>
          ) : <span className="min-h-9 content-center font-semibold">Documentation</span>}

          <div className="flex items-center gap-2">
            <Button type="button" variant="ghost" onClick={() => setCiteModalOpen(true)}>Cite this project</Button>
            {user && (
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button type="button" variant="outline" aria-label="Account menu" />}>Account</DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-56">
                  <p className="truncate px-2 py-2 text-xs text-muted-foreground">{user.email}</p>
                  <DropdownMenuItem onClick={() => setAccountModalOpen(true)}>
                    <UserIcon aria-hidden="true" className="size-4" /> Account settings
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => void signOut()} className="text-destructive">
                    <LogOut aria-hidden="true" className="size-4" /> Sign out
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </div>
        </div>
      </header>
      <CiteUsModal open={citeModalOpen} onOpenChange={setCiteModalOpen} />
      <AccountSettingsModal open={accountModalOpen} onOpenChange={setAccountModalOpen} />
    </>
  );
}
