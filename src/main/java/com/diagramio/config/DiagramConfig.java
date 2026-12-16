package com.diagramio.config;

import com.diagramio.domain.IdGenerator;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramService;
import com.diagramio.infrastructure.ReadModelProperties;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
@EnableConfigurationProperties(ReadModelProperties.class)
public class DiagramConfig {

    @Bean
    public DiagramService diagramService(DiagramRepository diagramRepository, IdGenerator ids) {
        return new DiagramService(diagramRepository, ids);
    }
}
