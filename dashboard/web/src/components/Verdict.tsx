import { ENDS, type End } from '../api'

export default function Verdict({ end }: { end: End }) {
  return <span className={`v ${end}`}>{ENDS[end]}</span>
}
