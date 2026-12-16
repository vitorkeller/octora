import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";

export function NotFoundPage() {
  return (
    <div className="flex w-full max-w-[640px] flex-1 flex-col items-center justify-center gap-4 py-20 text-center">
      <h1 className="text-2xl font-bold">Página não encontrada</h1>
      <p className="text-muted-foreground">
        O endereço que você abriu não existe no Octora.
      </p>
      <Button asChild variant="pill">
        <Link to="/">Voltar ao início</Link>
      </Button>
    </div>
  );
}
