import { zodResolver } from '@hookform/resolvers/zod';
import type { FieldValues, Resolver } from 'react-hook-form';
import type { z } from 'zod';

/**
 * zod 4 + @hookform/resolvers 5 split schema input/output types (defaults,
 * coerce). Forms here are typed on the output shape, so expose the resolver
 * as Resolver<TOutput>.
 */
export function zodFormResolver<TOutput extends FieldValues>(
  schema: z.ZodType<TOutput, unknown>,
): Resolver<TOutput> {
  return zodResolver(schema as never) as unknown as Resolver<TOutput>;
}
