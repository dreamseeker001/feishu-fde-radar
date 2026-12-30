import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { loadRadar, saveRadar } from '@client/src/api/radar';
import type { RadarSettings, RadarSnapshot } from '@shared/api.interface';

const KEY = ['radar', 'personal'] as const;

export function useRadar(personal: boolean) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: KEY,
    queryFn: () => loadRadar(),
    enabled: personal,
    retry: false,
    refetchOnWindowFocus: false,
    gcTime: 0,
  });
  const save = useMutation({
    mutationFn: (next: RadarSettings) => saveRadar(next),
    retry: false,
    onSuccess: async (updated: RadarSnapshot) => {
      client.setQueryData(KEY, updated);
      await client.invalidateQueries({queryKey: KEY});
    },
  });
  return { query, save };
}
