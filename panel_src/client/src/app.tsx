import React from 'react';
import { Route, Routes } from 'react-router-dom';

import RadarPage from './pages/Radar';
import NotFound from './pages/NotFound/NotFound';

const RoutesComponent = () => {
  return (
    <Routes>
      <Route index element={<RadarPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
};

export default RoutesComponent;
