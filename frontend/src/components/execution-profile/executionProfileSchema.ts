import { z } from 'zod';

const executionProfilePermissionSchema = z.object({
  name: z.string().optional(),
  capability: z.string(),
  reference_doctype: z.string().optional(),
  is_read_only: z.boolean().optional(),
});

export const executionProfileSchema = z.object({
  profile_name: z.string().min(1, 'Profile name is required'),
  disabled: z.boolean().default(false),
  approval_mode: z.enum(['Auto Approve', 'Ask Every Time', 'Never Allow']).default('Ask Every Time'),
  isolation_tier: z.enum(['Trusted', 'Restricted', 'Untrusted']).default('Restricted'),
  filesystem_policy: z.enum(['None', 'Scratch Only', 'Shared Directory']).default('None'),
  network_policy: z.string().optional(),
  allowed_modules: z.string().optional(),
  max_wall_time_s: z.coerce.number().min(1, 'Wall time limit must be at least 1s').default(30),
  max_cpu_seconds: z.coerce.number().min(1, 'CPU limit must be at least 1s').default(30),
  max_memory_mb: z.coerce.number().min(1, 'Memory limit must be at least 1MB').default(256),
  max_output_bytes: z.coerce.number().min(1024, 'Output limit must be at least 1024 bytes').default(1048576),
  permissions: z.array(executionProfilePermissionSchema).default([]),
});
