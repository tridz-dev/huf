import { useEffect, useState } from "react";
import { Button } from "../ui/button";
import { Check, Copy } from "lucide-react";
import { toast } from "sonner";
import { cn } from '@/lib/utils';
import { copyText } from '@/lib/clipboard';

export function CopyButton({ content, className, what = 'response' }: { content: string; className?: string; what?: string }) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) {
      return;
    }
    const timer = setTimeout(() => setCopied(false), 4000);
    return () => clearTimeout(timer);
  }, [copied]);

  const handleCopy = async () => {
    if (!content) {
      return;
    }

    try {
      if (!(await copyText(content))) throw new Error('Copy failed');
      setCopied(true);
      toast.success(`${what.charAt(0).toUpperCase()}${what.slice(1)} copied`);
    } catch (error) {
      console.error(error);
      toast.error(`Unable to copy ${what}`);
    }
  };
  return (
    <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className={cn("text-steel-soft hover:text-ink", copied && "text-good", className)}
          onClick={handleCopy}
          aria-label={copied ? 'Copied' : `Copy ${what}`}
          title={copied ? 'Copied' : `Copy ${what}`}
        >
          {copied ? <Check className="size-[14px]" /> : <Copy className="size-[14px]" />}
        </Button>
  )
}