import React from 'react'
import ReactDOM from 'react-dom/client'
import 'leaflet/dist/leaflet.css'
import 'leaflet.markercluster/dist/MarkerCluster.css'
import 'leaflet.markercluster/dist/MarkerCluster.Default.css'
import App from './App'
import { AuthProvider } from './auth/AuthContext'
import AuthGate from './auth/AuthGate'
import Splash from './components/splash/Splash'
import { JobTrackerProvider } from './state/jobTracker'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {/* Nothing of the app is mounted until someone has signed in; signing out unmounts it again. */}
    <AuthProvider>
      <AuthGate>
        <JobTrackerProvider>
          <App />
          <Splash />
        </JobTrackerProvider>
      </AuthGate>
    </AuthProvider>
  </React.StrictMode>,
)
