import { parseServerDate, useSiteTimezone } from "@/lib/serverTime";

/**
 * Hook form of formatTimeAgo: subscribes to the site time zone so naive Frappe datetimes are
 * interpreted in site time (and the label re-renders once the zone has loaded).
 */
export function useTimeAgo(date: string | Date | null | undefined): string {
  useSiteTimezone();
  return formatTimeAgo(date);
}

/**
 * Formats a date string or Date object into a human-readable "time ago" string
 * Examples: "5 mins ago", "2 hours ago", "3 days ago", "2 weeks ago", "1 month ago"
 * 
 * @param date - Date string or Date object
 * @returns Human-readable time ago string, or "Never" if date is invalid/null
 */
export function formatTimeAgo(date: string | Date | null | undefined): string {
  if (!date) return 'Never';
  
  try {
    const dateObj = parseServerDate(date);
    
    // Check if date is valid
    if (!dateObj) {
      return 'Never';
    }
    
    const now = new Date();
    const diffInMs = now.getTime() - dateObj.getTime();
    const diffInSeconds = Math.floor(diffInMs / 1000);
    const diffInMinutes = Math.floor(diffInSeconds / 60);
    const diffInHours = Math.floor(diffInMinutes / 60);
    const diffInDays = Math.floor(diffInHours / 24);
    const diffInWeeks = Math.floor(diffInDays / 7);
    const diffInMonths = Math.floor(diffInDays / 30);
    const diffInYears = Math.floor(diffInDays / 365);
    
    // Handle future dates
    if (diffInMs < 0) {
      return 'Just now';
    }
    
    // Less than a minute
    if (diffInSeconds < 60) {
      return 'Just now';
    }
    
    // Less than an hour
    if (diffInMinutes < 60) {
      return `${diffInMinutes} ${diffInMinutes === 1 ? 'min' : 'mins'} ago`;
    }
    
    // Less than a day
    if (diffInHours < 24) {
      return `${diffInHours} ${diffInHours === 1 ? 'hour' : 'hours'} ago`;
    }
    
    // Less than a week
    if (diffInDays < 7) {
      return `${diffInDays} ${diffInDays === 1 ? 'day' : 'days'} ago`;
    }
    
    // Less than a month
    if (diffInWeeks < 4) {
      return `${diffInWeeks} ${diffInWeeks === 1 ? 'week' : 'weeks'} ago`;
    }
    
    // Less than a year
    if (diffInMonths < 12) {
      return `${diffInMonths} ${diffInMonths === 1 ? 'month' : 'months'} ago`;
    }
    
    // Years
    return `${diffInYears} ${diffInYears === 1 ? 'year' : 'years'} ago`;
  } catch {
    return 'Never';
  }
}

/**
 * Calculate duration between start_time and end_time
 * Returns duration in seconds or minutes, or "Not available" if invalid
 */
export function calculateDuration(
  startTime: string | null | undefined,
  endTime: string | null | undefined
): string {
  if (!startTime || !endTime) {
    return 'Not available';
  }

  try {
    const start = parseServerDate(startTime);
    const end = parseServerDate(endTime);

    // Check if dates are valid
    if (!start || !end) {
      return 'Not available';
    }

    const diffInMs = end.getTime() - start.getTime();

    // Handle negative duration (end before start)
    if (diffInMs < 0) {
      return 'Not available';
    }

    const diffInSeconds = Math.floor(diffInMs / 1000);
    const diffInMinutes = Math.floor(diffInSeconds / 60);

    // If less than 60 seconds, show in seconds
    if (diffInSeconds < 60) {
      return `${diffInSeconds}s`;
    }

    // Otherwise show in minutes with seconds
    const remainingSeconds = diffInSeconds % 60;
    if (remainingSeconds === 0) {
      return `${diffInMinutes}m`;
    }
    return `${diffInMinutes}m ${remainingSeconds}s`;
  } catch {
    return 'Not available';
  }
}

/**
 * Converts a string to a Date object
 * @param value - String to convert
 * @returns Date object or null if invalid
 */
export function toDate(value?: string): Date | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

/**
 * Returns the start of the day for a given date
 * @param d - Date object
 * @returns Date object representing the start of the day
 */
export function startOfDay(d: Date) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}