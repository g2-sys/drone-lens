import { ref } from 'vue'

// Module-level singleton so SettingsView and GimbalJoystick share one flag.
const enabled = ref(localStorage.getItem('gimbal_keyboard') === 'true') // default OFF

export function useGimbalKeyboard() {
  function setEnabled(v: boolean): void {
    enabled.value = v
    localStorage.setItem('gimbal_keyboard', String(v))
  }
  return { enabled, setEnabled }
}
