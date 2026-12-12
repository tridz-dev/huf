import { useState } from "react";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";
import { isLoadableExternalImage } from "./markdownImages";

type AnchorProps = ComponentProps<"a"> & {
  node?: unknown;
  "data-blocked-image"?: string;
  "data-alt"?: string;
};

/**
 * Anchor renderer for assistant markdown. Normal links match Streamdown's
 * default look; blocked external images become a click-to-load control.
 */
export function MarkdownLink({ node: _node, className, children, ...props }: AnchorProps) {
  const [loaded, setLoaded] = useState(false);
  const blocked = props["data-blocked-image"] === "true";
  const href = props.href;

  if (blocked) {
    const alt = props["data-alt"] ?? "";
    if (loaded && isLoadableExternalImage(href)) {
      return (
        <img
          src={href}
          alt={alt}
          loading="lazy"
          referrerPolicy="no-referrer"
          className="my-2 inline-block max-w-full rounded-lg"
        />
      );
    }
    return (
      <a
        href={isLoadableExternalImage(href) ? href : undefined}
        role="button"
        data-testid="blocked-markdown-image"
        className="inline-block rounded bg-muted px-3 py-1 text-sm text-muted-foreground underline"
        onClick={(e) => {
          e.preventDefault();
          if (isLoadableExternalImage(href)) setLoaded(true);
        }}
      >
        {alt ? `External image: ${alt}` : "External image"} (click to load)
      </a>
    );
  }

  const { ["data-blocked-image"]: _b, ["data-alt"]: _a, ...rest } = props;
  return (
    <a
      className={cn("wrap-anywhere font-medium text-primary underline", className)}
      data-streamdown="link"
      rel="noreferrer"
      target="_blank"
      {...rest}
    >
      {children}
    </a>
  );
}
