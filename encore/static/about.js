// The About page: the sidebar's service lines, and the strip when something in the queue needs you.
import { api, refreshHealth, showNeeds } from './shell.js';

refreshHealth();
api('/api/queue').then(({ jobs }) => showNeeds(jobs)).catch(() => {});
