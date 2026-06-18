import React, { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  IconButton,
  MenuItem,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CloseIcon from '@mui/icons-material/Close';
import RefreshIcon from '@mui/icons-material/Refresh';
import RuleIcon from '@mui/icons-material/Rule';

type Assertion = {
  assertion_id: string;
  predicate: string;
  subject_id: string;
  object_id?: string;
  state: string;
  confidence?: number;
  properties: Record<string, unknown>;
};

type SourceExcerpt = {
  excerpt_id: string;
  origin_ref: string;
  text: string;
};

type ReviewItem = {
  review_item_id: string;
  summary: string;
  state: string;
  assertion_ids: string[];
  excerpt_ids: string[];
  assertions?: Assertion[];
  source_excerpts?: SourceExcerpt[];
};

type QueueResponse = {
  at_a_glance: { open_count: number };
  items: ReviewItem[];
};

interface EvidenceReviewQueueProps {
  currentRole?: string;
}

const reviewerRoles = new Set(['admin', 'reviewer']);

export const EvidenceReviewQueue: React.FC<EvidenceReviewQueueProps> = ({ currentRole }) => {
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>('');
  const [detail, setDetail] = useState<ReviewItem | null>(null);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isResolving, setIsResolving] = useState(false);
  const [filter, setFilter] = useState('all');
  const canResolve = reviewerRoles.has(currentRole || '');

  const visibleItems = useMemo(
    () => items.filter((item) => filter === 'all' || item.state === filter),
    [items, filter],
  );

  const fetchQueue = async () => {
    setError('');
    setIsLoading(true);
    try {
      const response = await axios.get<QueueResponse>('/api/evidence-hub/runtime/review-queue');
      setItems(response.data.items);
      const nextId = response.data.items[0]?.review_item_id || '';
      setSelectedId((current) => current || nextId);
      setStatus(`${response.data.at_a_glance.open_count} open`);
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail || 'Review queue failed' : 'Review queue failed');
    } finally {
      setIsLoading(false);
    }
  };

  const fetchDetail = async (reviewItemId: string) => {
    if (!reviewItemId) {
      setDetail(null);
      return;
    }
    setError('');
    try {
      const response = await axios.get<{ review_item: ReviewItem }>(
        `/api/evidence-hub/runtime/review-items/${reviewItemId}`,
      );
      setDetail(response.data.review_item);
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail || 'Review item failed' : 'Review item failed');
    }
  };

  const resolveItem = async (action: 'accept' | 'reject' | 'not_assessed') => {
    if (!detail) return;
    setError('');
    setIsResolving(true);
    try {
      const response = await axios.post<{ review_item: ReviewItem }>(
        `/api/evidence-hub/runtime/review-items/${detail.review_item_id}/resolve`,
        { action },
      );
      setDetail(response.data.review_item);
      await fetchQueue();
      setStatus(`${action.replace('_', ' ')} saved`);
    } catch (err) {
      setError(axios.isAxiosError(err) ? err.response?.data?.detail || 'Review decision failed' : 'Review decision failed');
    } finally {
      setIsResolving(false);
    }
  };

  useEffect(() => {
    fetchQueue();
  }, []);

  useEffect(() => {
    fetchDetail(selectedId);
  }, [selectedId]);

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
        <Stack direction="row" spacing={1} alignItems="center">
          <RuleIcon color="primary" />
          <Typography variant="h6">Review Queue</Typography>
          {status && <Chip label={status} size="small" />}
        </Stack>
        <Stack direction="row" spacing={1} alignItems="center">
          <TextField select size="small" label="Filter" value={filter} onChange={(event) => setFilter(event.target.value)}>
            <MenuItem value="all">All</MenuItem>
            <MenuItem value="open">Open</MenuItem>
            <MenuItem value="resolved">Resolved</MenuItem>
          </TextField>
          <Tooltip title="Refresh">
            <IconButton onClick={fetchQueue} disabled={isLoading}>
              <RefreshIcon />
            </IconButton>
          </Tooltip>
        </Stack>
      </Box>
      {error && <Alert severity="error">{error}</Alert>}
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', lg: 'minmax(360px, 0.9fr) 1.1fr' }, gap: 2 }}>
        <TableContainer component={Paper} variant="outlined">
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Item</TableCell>
                <TableCell>Status</TableCell>
                <TableCell align="right">Assertions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {isLoading && (
                <TableRow><TableCell colSpan={3}><CircularProgress size={20} /></TableCell></TableRow>
              )}
              {!isLoading && visibleItems.length === 0 && (
                <TableRow><TableCell colSpan={3}>No open review items</TableCell></TableRow>
              )}
              {visibleItems.map((item) => (
                <TableRow
                  key={item.review_item_id}
                  selected={item.review_item_id === selectedId}
                  hover
                  onClick={() => setSelectedId(item.review_item_id)}
                  sx={{ cursor: 'pointer' }}
                >
                  <TableCell>{item.summary}</TableCell>
                  <TableCell><Chip label={item.state} size="small" /></TableCell>
                  <TableCell align="right">{item.assertion_ids.length}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        <Paper variant="outlined" sx={{ p: 2, minHeight: 320 }}>
          {detail ? (
            <Stack spacing={2}>
              <Box>
                <Typography variant="subtitle1">{detail.summary}</Typography>
                <Typography variant="body2" color="text.secondary">{detail.review_item_id}</Typography>
              </Box>
              <Divider />
              <Stack spacing={1}>
                {(detail.assertions || []).map((assertion) => (
                  <Box key={assertion.assertion_id} sx={{ display: 'grid', gap: 0.5 }}>
                    <Typography variant="body2">{assertion.predicate}: {assertion.subject_id}{assertion.object_id ? ` -> ${assertion.object_id}` : ''}</Typography>
                    <Typography variant="caption" color="text.secondary">{assertion.assertion_id} · {assertion.state}</Typography>
                  </Box>
                ))}
              </Stack>
              <Divider />
              <Stack spacing={1}>
                {(detail.source_excerpts || []).map((excerpt) => (
                  <Box key={excerpt.excerpt_id}>
                    <Typography variant="caption" color="text.secondary">{excerpt.origin_ref}</Typography>
                    <Typography variant="body2">{excerpt.text}</Typography>
                  </Box>
                ))}
              </Stack>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
                <Button startIcon={<CheckCircleIcon />} variant="contained" disabled={!canResolve || isResolving} onClick={() => resolveItem('accept')}>Accept</Button>
                <Button startIcon={<CloseIcon />} variant="outlined" color="error" disabled={!canResolve || isResolving} onClick={() => resolveItem('reject')}>Reject</Button>
                <Button variant="outlined" disabled={!canResolve || isResolving} onClick={() => resolveItem('not_assessed')}>Not Assessed</Button>
              </Stack>
            </Stack>
          ) : (
            <Typography color="text.secondary">No item selected</Typography>
          )}
        </Paper>
      </Box>
    </Box>
  );
};
