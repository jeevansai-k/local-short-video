import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import Downloads from "./pages/Downloads";
import Models from "./pages/Models";
import Pipeline from "./pages/Pipeline";
import Projects from "./pages/Projects";
import Review from "./pages/Review";
import SettingsPage from "./pages/Settings";
import StoryStudio from "./pages/StoryStudio";

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/projects" element={<Projects />} />
        <Route path="/projects/:project" element={<Projects />} />
        <Route path="/studio" element={<StoryStudio />} />
        <Route path="/studio/:project/:story" element={<StoryStudio />} />
        <Route path="/pipeline" element={<Pipeline />} />
        <Route path="/pipeline/:project/:story" element={<Pipeline />} />
        <Route path="/review" element={<Review />} />
        <Route path="/review/:project/:story" element={<Review />} />
        <Route path="/models" element={<Models />} />
        <Route path="/downloads" element={<Downloads />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Dashboard />} />
      </Routes>
    </Layout>
  );
}
