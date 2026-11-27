import { Assets } from './Assets'

export function DataSources({ onNotify }: { onNotify: (message: string) => void }) {
  return <Assets fixedType="datasource" onNotify={onNotify} />
}
