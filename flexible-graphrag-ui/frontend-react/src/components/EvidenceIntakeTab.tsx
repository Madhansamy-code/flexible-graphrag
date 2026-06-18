import React, { useState } from 'react';
import axios from 'axios';
import {
  Alert,
  Box,
  Button,
  TextField,
  Typography,
} from '@mui/material';
import { Theme } from '@mui/material/styles';

interface EvidenceIntakeTabProps {
  currentTheme: Theme;
}

export const EvidenceIntakeTab: React.FC<EvidenceIntakeTabProps> = ({ currentTheme: _currentTheme }) => {
  const [evidenceId, setEvidenceId] = useState('');
  const [summary, setSummary] = useState('');
  const [source, setSource] = useState('');
  const [originRef, setOriginRef] = useState('');
  const [frTags, setFrTags] = useState('');
  const [assetId, setAssetId] = useState('');
  const [assetName, setAssetName] = useState('');
  const [citation, setCitation] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const submitEvidence = async () => {
    setError('');
    setMessage('');
    setIsSubmitting(true);
    try {
      const response = await axios.post('/api/evidence-hub/intake', {
        evidence_id: evidenceId.trim(),
        summary: summary.trim(),
        source: source.trim(),
        origin_ref: originRef.trim() || undefined,
        fr_tags: frTags.split(',').map((item) => item.trim()).filter(Boolean),
        asset_id: assetId.trim() || undefined,
        asset_name: assetName.trim() || undefined,
        citation: citation.trim() || undefined,
      });
      setMessage(`Accepted ${response.data.evidence.node_id}`);
    } catch (err) {
      const detail = axios.isAxiosError(err)
        ? err.response?.data?.detail || 'Evidence intake failed'
        : 'Evidence intake failed';
      setError(detail);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Box sx={{ p: 3, maxWidth: 760 }}>
      <Typography variant="h6" sx={{ mb: 2 }}>
        Manual Evidence
      </Typography>
      <Box sx={{ display: 'grid', gap: 2 }}>
        <TextField label="Evidence ID" value={evidenceId} onChange={(event) => setEvidenceId(event.target.value)} fullWidth />
        <TextField label="Summary" value={summary} onChange={(event) => setSummary(event.target.value)} multiline minRows={3} fullWidth />
        <TextField label="Source" value={source} onChange={(event) => setSource(event.target.value)} fullWidth />
        <TextField label="Origin ref" value={originRef} onChange={(event) => setOriginRef(event.target.value)} fullWidth />
        <TextField label="FR tags" value={frTags} onChange={(event) => setFrTags(event.target.value)} fullWidth />
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
          <TextField label="Asset ID" value={assetId} onChange={(event) => setAssetId(event.target.value)} fullWidth />
          <TextField label="Asset name" value={assetName} onChange={(event) => setAssetName(event.target.value)} fullWidth />
        </Box>
        <TextField label="Citation" value={citation} onChange={(event) => setCitation(event.target.value)} fullWidth />
        <Button
          variant="contained"
          onClick={submitEvidence}
          disabled={isSubmitting || !evidenceId.trim() || !summary.trim() || !source.trim()}
        >
          Accept Evidence
        </Button>
        {message && <Alert severity="success">{message}</Alert>}
        {error && <Alert severity="error">{error}</Alert>}
      </Box>
    </Box>
  );
};
